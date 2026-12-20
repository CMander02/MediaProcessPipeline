"""OpenAI-compatible audio transcription with bounded uploads and resumable chunks."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import tempfile
import wave
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx

from app.core.atomic_file import atomic_write_text
from app.core.model_router import ASRBinding, resolve_asr_binding
from app.core.network import httpx_client_kwargs
from app.core.paths import get_workspace_paths
from app.core.settings import get_runtime_settings
from app.core.workspace_lifecycle import run_in_thread
from app.models import TranscriptSegment
from app.services.recognition.chunking import ASRChunker, AudioChunk

logger = logging.getLogger(__name__)


def _segments(payload: dict, chunk: AudioChunk) -> tuple[list[dict], str | None]:
    """Project each provider timestamp onto the original recording."""
    if not isinstance(payload, dict):
        raise ValueError("语音识别接口返回内容无效")
    rows = payload.get("segments")
    if rows:
        if not isinstance(rows, list):
            raise ValueError("分段时间戳格式无效")
        result = []
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("text"), str):
                raise ValueError("识别结果缺少分段文字")
            text = row["text"].strip()
            if not text:
                continue
            try:
                start, end = float(row["start"]), float(row["end"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError("识别结果缺少有效时间戳") from exc
            if not math.isfinite(start) or not math.isfinite(end) or end <= start:
                raise ValueError("语音识别接口返回的时间范围无效")
            start = round(max(chunk.start, chunk.start + start), 3)
            end = round(min(chunk.end, chunk.start + end), 3)
            if end <= start:
                raise ValueError("识别时间戳超出上传片段范围")
            result.append({"start": start, "end": end, "text": text})
        if result:
            return result, "api_segments"
    text = payload.get("text")
    alternatives = payload.get("results")
    if text is None and isinstance(alternatives, list) and alternatives and isinstance(alternatives[0], dict):
        text = alternatives[0].get("text")
    if not isinstance(text, str):
        raise ValueError("语音识别接口未返回文字")
    if not text.strip():
        return [], None
    return [{"start": chunk.start, "end": chunk.end, "text": text.strip()}], "chunk"


def _restorable(saved: dict, inputs: dict, chunks: list[AudioChunk]) -> bool:
    """Reject a damaged checkpoint before skipping any uploads."""
    if not isinstance(saved, dict) or saved.get("inputs") != inputs:
        return False
    n = saved.get("completed")
    rows = saved.get("segments")
    if type(n) is not int or not 0 < n <= len(chunks) or not isinstance(rows, list):
        return False
    if saved.get("timestamp_source") not in (None, "api_segments", "chunk", "mixed"):
        return False
    if saved.get("language") is not None and not isinstance(saved["language"], str):
        return False
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("text"), str) or not row["text"].strip():
            return False
        start, end = row.get("start"), row.get("end")
        if type(start) not in (int, float) or type(end) not in (int, float):
            return False
        if not 0 <= start < end <= chunks[n - 1].end:
            return False
    return True


def _upload_limits(binding: ASRBinding) -> tuple[float, int]:
    config = binding.request_kwargs
    params = config.get("default_params") or {}
    mb_limit = 50 if binding.provider == "siliconflow" else 25
    max_bytes = int(min(mb_limit, float(params.get("max_file_mb") or mb_limit)) * 1_000_000)
    # ffmpeg exports mono 16 kHz, signed 16-bit PCM. Leave space for the WAV header.
    seconds = min(
        float(config.get("max_chunk_sec") or 30), float(params.get("max_duration_sec") or 3600),
        300 if config.get("timestamp_mode") == "qwen_forced" else 3600,
        (max_bytes - 2048) // 32000,
    )
    if not math.isfinite(seconds) or seconds < 1:
        raise ValueError("语音识别接口的上传限制过小")
    return seconds, max_bytes


def _pause_chunks(spans: list[AudioChunk], duration: float, limit: float) -> list[AudioChunk]:
    """Retain all audio. Prefer a pause in the last 40% of each upload window."""
    # Quantize each pause once. Rounding the two ends of a window separately
    # can make a 30-second request 16 samples too long at a half-ms midpoint.
    total_ms = math.ceil(round(duration * 1000, 6))
    limit_ms = max(1, int(limit * 1000))
    pauses = (
        round((a.end + b.start) * 500)
        for a, b in zip(spans, spans[1:]) if a.end < b.start
    )
    pause = next(pauses, None)
    chunks = []
    start = 0
    while total_ms - start > limit_ms:
        boundary = min(start + limit_ms, total_ms - min(1000, limit_ms // 3))
        cut = boundary
        while pause is not None and pause <= boundary:
            if pause >= start + 0.6 * limit_ms:
                cut = pause
            pause = next(pauses, None)
        chunks.append(AudioChunk(start / 1000, cut / 1000))
        start = cut
    chunks.append(AudioChunk(start / 1000, total_ms / 1000))
    return chunks


def _plan_chunks(chunker: ASRChunker, audio: Path, binding: ASRBinding, seconds: float):
    strategy = binding.chunk_strategy or "ffmpeg"
    if binding.provider == "siliconflow" and strategy in {"auto", "vad"}:
        path = chunker.silero_onnx_model_path
        if path and Path(path).is_file():
            # Native sherpa supports Silero exports with separate h/c states
            # as well as single-state models. It streams long recordings.
            try:
                spans = chunker.sherpa_vad_chunks(
                    audio, model_path=path, max_duration=seconds, min_silence_duration=0.2,
                )
                if strategy == "vad":
                    return spans, "sherpa_vad"
                duration = chunker.probe_duration(audio)
                return _pause_chunks(spans, duration, seconds), "pause"
            except (RuntimeError, OSError, ValueError, ImportError) as exc:
                if strategy == "vad":
                    raise
                logger.warning(
                    "SiliconFlow VAD unavailable, using fixed chunks (%s)", type(exc).__name__
                )
        if strategy == "auto":
            strategy = "ffmpeg"
    chunks = chunker.chunks(
        audio, strategy=strategy, max_duration=seconds, allow_fallback=strategy != "vad",
    )
    # Avoid a separate request for a few trailing samples. Keep the rest of
    # the fixed-size windows and never cross a VAD gap.
    if binding.provider == "siliconflow" and strategy == "ffmpeg" and len(chunks) > 1:
        previous, last = chunks[-2:]
        if last.end - last.start < min(1.0, seconds / 2):
            cut = round((previous.start + last.end) / 2, 3)
            chunks[-2:] = [AudioChunk(previous.start, cut), AudioChunk(cut, last.end)]
    # Some VAD implementations return one full clip for a silent recording.
    bounded = []
    for part in chunks:
        if part.end - part.start > seconds + 0.001:
            bounded.extend(chunker._split_evenly(part, seconds))
        else:
            bounded.append(part)
    return bounded, strategy


def _align_transcript(
    audio: Path, segments: list[dict], language: str | None, config: dict, progress,
):
    """Align cached text locally. A failure here must not cause a repeat API charge."""
    from app.core.compute_device import supports_model_residency
    from app.services.recognition.alignment import get_qwen_forced_aligner
    from app.services.recognition.pcm import load_mono_16k
    from app.services.recognition.sherpa_onnx_asr import _merge_timed_units

    samples = load_mono_16k(audio)
    aligner = get_qwen_forced_aligner()
    utterances = [row for row in segments if any(ch.isalnum() for ch in row["text"])]
    if not utterances:
        return segments
    audios = [
        (samples[round(row["start"] * 16000):round(row["end"] * 16000)], 16000)
        for row in utterances
    ]
    keep = False
    try:
        units = aligner.align_batch(
            audios, [row["text"] for row in utterances], language or "auto",
            model_path=config["aligner_model_path"], device=config["aligner_device"],
            progress_callback=progress,
        )
        if len(units) != len(utterances) or not all(units):
            raise RuntimeError("时间戳对齐不完整，已保留云端识别断点")
        aligned = []
        batches = iter(units)
        for row in segments:
            if not any(ch.isalnum() for ch in row["text"]):
                aligned.append(row)
                continue
            merged = _merge_timed_units(
                next(batches), offset=row["start"], end_bound=row["end"], pause_sec=0.28,
            )
            if not merged:
                raise RuntimeError("时间戳对齐没有返回文字，已保留云端识别断点")
            for cue in merged:
                cue["end"] = min(cue["end"], row["end"])
                if cue["start"] < row["start"] or cue["end"] <= cue["start"]:
                    raise RuntimeError("对齐时间戳超出音频分段，已保留云端识别断点")
            aligned.extend(merged)
        keep = supports_model_residency(probe=False)
        return aligned
    finally:
        if not keep:
            aligner.release()


async def _post_chunk(
    client: httpx.AsyncClient, binding: ASRBinding, wav: Path, verbose: bool,
    on_retry: Callable[[float], None],
) -> dict:
    # On the hosted SenseVoice endpoint 399 samples return HTTP 500, while
    # 400 are accepted. Do not retry a deterministic short-input failure.
    if (
        binding.provider == "siliconflow"
        and binding.model == "FunAudioLLM/SenseVoiceSmall"
        and urlsplit(binding.request_kwargs["endpoint"]).hostname == "api.siliconflow.cn"
        and wav.stat().st_size < 4096
    ):
        with wave.open(str(wav), "rb") as audio:
            if audio.getnframes() * 1000 < audio.getframerate() * 25:
                raise ValueError("SenseVoiceSmall 音频不足 25 毫秒，请合并到相邻片段")
    params = binding.request_kwargs.get("default_params") or {}
    headers = {"Authorization": f"Bearer {binding.api_key}"} if binding.api_key else {}
    for attempt in range(3):
        with wav.open("rb") as stream:
            files = [
                (params.get("file_field") or "file", ("chunk.wav", stream, "audio/wav")),
                (params.get("model_field") or "model", (None, binding.model)),
            ]
            if verbose:
                files.extend([
                    ("response_format", (None, "verbose_json")),
                    ("timestamp_granularities[]", (None, "segment")),
                ])
            language = (binding.language or "").strip().lower().replace("_", "-").split("-")[0]
            if language not in {"", "auto", "unknown", "und"} and params.get("include_language", binding.provider != "siliconflow"):
                files.append(("language", (None, language)))
            try:
                response = await client.post(binding.request_kwargs["endpoint"], headers=headers, files=files)
            except httpx.TransportError as exc:
                if attempt == 2 or not isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
                    raise RuntimeError(f"连接语音识别接口失败（{type(exc).__name__}）") from exc
                delay = 2 ** attempt
            else:
                status = response.status_code
                if 200 <= status < 300:
                    return response.json()
                # Do not copy potentially sensitive error bodies or signed URLs into the task.
                if status not in {429, 500, 502, 503, 504} or attempt == 2:
                    hint = {401: "检查 API 密钥", 403: "检查模型访问权限", 413: "缩短音频分段",
                            429: "已达限额，请稍后从断点继续"}.get(status, "请检查模型和接口配置")
                    raise RuntimeError(f"{binding.provider} HTTP {status}，{hint}")
                try:
                    delay = float(response.headers.get("Retry-After", 2 ** (attempt + 1)))
                except ValueError:
                    delay = 2 ** (attempt + 1)
                if not math.isfinite(delay) or delay > 60:
                    raise RuntimeError(f"{binding.provider} HTTP {status}，等待时间较长，请稍后从断点继续")
        delay = max(1, delay)
        on_retry(delay)
        await asyncio.sleep(delay)
    raise RuntimeError("语音识别接口不可用")


class CloudASRService:
    def __init__(self, provider: str):
        self.provider = provider

    def transcribe(
        self, audio_path: str, language: str | None = None, diarize: bool = False,
        num_speakers: int | None = None, chunk_strategy: str | None = None,
    ) -> dict[str, Any]:
        binding = resolve_asr_binding(get_runtime_settings(), {
            "asr_provider": self.provider, "asr_chunk_strategy": chunk_strategy,
            "num_speakers": num_speakers, "disable_diarization": not diarize,
        }, language)
        return asyncio.run(self.transcribe_async(audio_path, binding))

    async def transcribe_async(
        self, audio_path: str, binding: ASRBinding, *, output_dir: Path | str | None = None,
        progress_callback: Callable[[dict], None] | None = None,
    ) -> dict[str, Any]:
        if not binding.configured:
            raise RuntimeError(binding.reason or "请先配置语音识别接口")
        audio = Path(audio_path)
        config = binding.request_kwargs
        url = config["endpoint"]
        params = config.get("default_params") or {}
        verbose = binding.provider == "groq" or params.get("response_format") == "verbose_json"
        seconds, max_bytes = _upload_limits(binding)
        settings = get_runtime_settings()
        chunker = ASRChunker(silero_onnx_model_path=settings.sherpa_vad_model_path)
        forced = config.get("timestamp_mode") == "qwen_forced"
        if forced and not await run_in_thread(Path(config["aligner_model_path"]).is_dir):
            raise RuntimeError("Qwen3 ForcedAligner 模型目录不存在，请先检查路径")
        chunks, strategy = await run_in_thread(_plan_chunks, chunker, audio, binding, seconds)
        if not chunks or any(c.end <= c.start or c.end - c.start > seconds + 0.001 for c in chunks):
            raise ValueError("音频分段时长无效，请检查音频或切分设置")
        stat = audio.stat()
        # No API key, headers, query string or media bytes in the checkpoint.
        address = urlsplit(url)
        inputs = {
            "audio": str(audio.resolve()), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns,
            "provider": binding.provider, "endpoint": [address.scheme, address.hostname, address.port, address.path],
            "model": binding.model, "language": binding.language, "verbose": verbose,
            "chunks": [[part.start, part.end] for part in chunks],
        }
        checkpoint = Path(output_dir) / ".cloud-asr-checkpoint.json" if output_dir else None
        segments, completed, detected = [], 0, binding.language
        timestamp_source = None
        if checkpoint and checkpoint.is_file():
            try:
                saved = json.loads(checkpoint.read_text(encoding="utf-8"))
                if _restorable(saved, inputs, chunks):
                    segments, completed = saved["segments"], saved["completed"]
                    detected = saved.get("language") or detected
                    timestamp_source = saved.get("timestamp_source") or ("mixed" if segments else None)
            except (OSError, ValueError, AttributeError):
                pass

        def progress(message):
            if progress_callback:
                progress_callback({"phase": "transcribing", "progress": completed / max(len(chunks), 1),
                                   "message": message})

        root = get_workspace_paths(settings.data_root).temporary("cloud-asr")
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as folder:
            wav = Path(folder) / "chunk.wav"
            async with httpx.AsyncClient(
                timeout=config["timeout_sec"], **httpx_client_kwargs(url),
            ) as client:
                for index in range(completed, len(chunks)):
                    part = chunks[index]
                    label = f"{binding.provider} 音频片段 {index + 1}/{len(chunks)}"
                    progress(f"正在识别 {label}")
                    try:
                        await run_in_thread(chunker.export_wav, audio, part, wav)
                        if wav.stat().st_size > max_bytes:
                            raise ValueError("文件超过上传上限，请缩短分段")
                        payload = await _post_chunk(
                            client, binding, wav, verbose,
                            lambda delay: progress(f"{label} 暂时不可用，{delay:g} 秒后重试"),
                        )
                        rows, source = _segments(payload, part)
                        segments.extend(rows)
                        if source:
                            timestamp_source = source if timestamp_source in (None, source) else "mixed"
                        if (not detected or detected in {"auto", "unknown", "und"}) and isinstance(payload.get("language"), str):
                            detected = payload["language"]
                    except (RuntimeError, OSError, ValueError, KeyError, TypeError) as exc:
                        raise RuntimeError(f"{label} 识别失败，{exc}") from exc
                    finally:
                        wav.unlink(missing_ok=True)
                    completed = index + 1
                    if checkpoint:
                        await run_in_thread(atomic_write_text, checkpoint, json.dumps({
                            "inputs": inputs, "completed": completed, "segments": segments,
                            "language": detected, "timestamp_source": timestamp_source,
                        }, ensure_ascii=False))
        progress(f"已完成 {completed} 个音频片段")
        if forced and segments:
            def report(done, total):
                if progress_callback:
                    progress_callback({"phase": "aligning", "progress": done / max(1, total),
                                       "message": f"正在本地对齐云端文字 {done}/{total}"})

            report(0, len(segments))
            segments = await run_in_thread(
                _align_transcript, audio, segments, detected, config, report
            )
            timestamp_source = "qwen_forced"
        return {
            "language": detected or "unknown", "segments": segments, "model": binding.model,
            "timestamp_source": timestamp_source,
            "metadata": {"chunk_count": completed, "max_chunk_sec": seconds,
                         "max_file_bytes": max_bytes, "chunk_strategy": strategy},
        }

    def to_segments(self, result: dict[str, Any]) -> list[TranscriptSegment]:
        return [TranscriptSegment.model_validate(row) for row in result.get("segments", [])]

    def to_srt(self, segments: list[TranscriptSegment]) -> str:
        from app.core.pipeline_steps.transcript import _render_recognition_srt

        return _render_recognition_srt([segment.model_dump() for segment in segments])


@lru_cache(maxsize=16)
def get_cloud_asr_service(provider: str) -> CloudASRService:
    return CloudASRService(provider)
