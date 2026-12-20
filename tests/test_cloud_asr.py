from __future__ import annotations

import asyncio
import json
import shutil
import sys
import wave
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.api.routes import settings as settings_api
from app.core import settings
from app.core.model_router import resolve_asr_binding
from app.services import recognition
from app.services.recognition import cloud_asr as cloud
from app.services.recognition.chunking import AudioChunk


def test_siliconflow_effective_wav_cap_and_api_only_config(tmp_path):
    runtime = settings.RuntimeSettings(
        asr_provider="siliconflow", siliconflow_api_key="test",
        siliconflow_asr_max_chunk_sec=3600, siliconflow_asr_chunk_strategy="auto",
        siliconflow_asr_timestamp_mode="qwen_forced", qwen3_aligner_model_path=str(tmp_path),
        pyannote_model_path=str(tmp_path), enable_diarization=True,
    )
    local = resolve_asr_binding(runtime)
    assert local.request_kwargs["timestamp_mode"] == "qwen_forced"
    assert cloud._upload_limits(local) == (300, 50_000_000)
    pure = resolve_asr_binding(runtime, {"api_flow": True})
    assert not pure.diarize
    assert pure.chunk_strategy == "ffmpeg"
    assert pure.request_kwargs["timestamp_mode"] == "auto"
    assert cloud._upload_limits(pure) == (1562, 50_000_000)
    assert "aligner_model_path" not in pure.request_kwargs


def test_pause_cut_is_lossless_and_never_exceeds_the_limit():
    spans = [AudioChunk(0, 23), AudioChunk(24, 34), AudioChunk(35, 64)]
    parts = cloud._pause_chunks(spans, 64.5, 30)
    assert parts[0] == AudioChunk(0, 23.5)
    assert parts[-1].end == 64.5
    assert all(0 < c.end - c.start <= 30 for c in parts)
    assert all(p.end == q.start for p, q in zip(parts, parts[1:]))


@pytest.mark.parametrize("limit,left,right", [(30, 17.9, 18.101), (300, 179.908, 180.109)])
def test_half_millisecond_pause_respects_the_sample_budget(limit, left, right):
    duration = 2 * limit
    parts = cloud._pause_chunks(
        [AudioChunk(0, left), AudioChunk(right, duration)], duration, limit
    )
    assert len(parts) == 3
    assert left < parts[0].end < right
    assert all(p.end == q.start for p, q in zip(parts, parts[1:]))
    counts = [round(p.end * 16000) - round(p.start * 16000) for p in parts]
    assert sum(counts) == duration * 16000
    assert max(counts) <= limit * 16000


def test_auto_prefers_native_silero_then_falls_back_without_a_model(tmp_path, monkeypatch):
    vad = tmp_path / "model.onnx"
    vad.touch()
    runtime = settings.RuntimeSettings(
        asr_provider="siliconflow", siliconflow_api_key="test",
        siliconflow_asr_chunk_strategy="auto", sherpa_vad_model_path=str(vad),
    )
    binding = resolve_asr_binding(runtime)
    chunker = cloud.ASRChunker(silero_onnx_model_path=str(vad))
    monkeypatch.setattr(chunker, "probe_duration", lambda _: 35)
    monkeypatch.setattr(chunker, "sherpa_vad_chunks", lambda *args, **kw: [
        AudioChunk(1, 24), AudioChunk(25, 34),
    ])
    parts, strategy = cloud._plan_chunks(chunker, tmp_path / "audio", binding, 30)
    assert strategy == "pause" and parts == [AudioChunk(0, 24.5), AudioChunk(24.5, 35)]
    vad.unlink()
    parts, strategy = cloud._plan_chunks(chunker, tmp_path / "audio", binding, 30)
    assert strategy == "ffmpeg" and parts == [AudioChunk(0, 30), AudioChunk(30, 35)]


@pytest.mark.parametrize("frames", [1, 16000 * 30, 16000 * 30 + 1, 16000 * 30 + 10])
def test_pcm_cut_retains_last_sample_without_an_empty_request(frames, tmp_path, monkeypatch):
    path = tmp_path / "录音.wav"
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        f.writeframes(b"\0\0" * (frames - 1) + b"\1\0")
    chunker = cloud.ASRChunker()
    monkeypatch.setattr(chunker, "probe_duration", lambda _: frames / 16000)
    binding = resolve_asr_binding(settings.RuntimeSettings(asr_provider="siliconflow"))
    chunks, _ = cloud._plan_chunks(chunker, path, binding, 30)
    data = []
    for item in chunks:
        wav = tmp_path / "out.wav"
        chunker.export_wav(path, item, wav)
        with wave.open(str(wav), "rb") as f:
            assert 0 < f.getnframes() <= 16000 * 30
            data.append(f.readframes(f.getnframes()))
    assert b"".join(data) == b"\0\0" * (frames - 1) + b"\1\0"


@pytest.fixture
def audio(tmp_path, monkeypatch):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg required")
    rt = settings.RuntimeSettings(
        data_root=str(tmp_path / "workspace"),
        asr_provider="groq", groq_api_key="groq-dummy-test", groq_asr_max_chunk_sec=1,
        siliconflow_api_key="sf-dummy-test", siliconflow_asr_max_chunk_sec=1,
        enable_diarization=False,
    )
    monkeypatch.setattr(settings, "_runtime_settings", rt)
    path = tmp_path / "录音✨.wav"
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(16000)
        f.writeframes(b"\0" * (16000 * 2 * 3))
    return path


def transport(monkeypatch, handler):
    monkeypatch.setattr(cloud, "httpx_client_kwargs", lambda _: {"transport": httpx.MockTransport(handler)})


@pytest.mark.asyncio
@pytest.mark.parametrize("frames", [1, 399, 400, 401])
async def test_sensevoice_minimum_is_measured_in_samples_before_upload(audio, monkeypatch, frames):
    with wave.open(str(audio), "wb") as handle:
        handle.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        handle.writeframes(b"\x00\x00" * frames)
    requests = []

    async def handler(request):
        requests.append(request.url.host)
        return httpx.Response(200, json={"text": ""})

    transport(monkeypatch, handler)
    if frames < 400:
        with pytest.raises(RuntimeError, match="不足 25 毫秒"):
            await recognition.transcribe_audio(str(audio), provider="siliconflow")
        assert not requests
    else:
        output = await recognition.transcribe_audio(str(audio), provider="siliconflow")
        assert output["segments"] == []
        assert requests == ["api.siliconflow.cn"]


@pytest.mark.asyncio
async def test_alignment_retry_reuses_cloud_results_and_preserves_timing(
    audio, monkeypatch, tmp_path,
):
    from app.services.recognition import alignment

    runtime = settings.get_runtime_settings()
    runtime.siliconflow_asr_timestamp_mode = "qwen_forced"
    runtime.qwen3_aligner_model_path = str(tmp_path)
    calls = []
    progress = []

    async def respond(req):
        calls.append(req.url.path)
        return httpx.Response(200, json={"text": "今天开会"})

    class Aligner:
        fail = True

        def align_batch(self, audios, texts, language, **kwargs):
            assert len(audios) == len(texts) == 3
            assert language == "zh"
            if self.fail:
                raise RuntimeError("alignment failed")
            kwargs["progress_callback"](3, 3)
            return [[{"text": "今天", "start": 0, "end": .25},
                     {"text": "开会", "start": .6, "end": 1}] for _ in texts]

        def release(self):
            pass

    aligner = Aligner()
    monkeypatch.setattr(alignment, "get_qwen_forced_aligner", lambda: aligner)
    transport(monkeypatch, respond)
    out = tmp_path / "aligned"

    async def transcribe():
        return await recognition.transcribe_audio(
            str(audio), provider="siliconflow", language="zh", output_dir=out,
            progress_callback=progress.append,
        )

    with pytest.raises(RuntimeError, match="alignment failed"):
        await transcribe()
    assert (out / ".cloud-asr-checkpoint.json").exists()
    assert len(calls) == 3
    aligner.fail = False
    progress.clear()
    result = await transcribe()
    assert len(calls) == 3 and not (out / ".cloud-asr-checkpoint.json").exists()
    assert result["timestamp_source"] == "qwen_forced"
    assert [row["start"] for row in result["segments"]] == [0, .6, 1, 1.6, 2, 2.6]
    values = [update["progress"] for update in progress]
    assert values == sorted(values) and values[-1] == 1


@pytest.mark.asyncio
async def test_api_flow_does_not_start_local_aligner_or_diarizer(audio, tmp_path, monkeypatch):
    runtime = settings.get_runtime_settings()
    runtime.enable_diarization = True
    runtime.pyannote_model_path = str(tmp_path)
    runtime.siliconflow_asr_timestamp_mode = "qwen_forced"
    runtime.qwen3_aligner_model_path = ""
    transport(monkeypatch, lambda _: httpx.Response(200, json={"text": "开会了"}))
    result = await recognition.transcribe_audio(
        str(audio), provider="siliconflow", api_flow=True, workflow={"diarize": True},
    )
    assert result["diarization"] == "none" and result["timestamp_source"] == "chunk"


@pytest.mark.asyncio
async def test_groq_multipart_retries_offsets_and_does_not_send_original_filename(audio, monkeypatch, tmp_path):
    calls, progress = [], []
    async def respond(req):
        assert str(req.url) == "https://api.groq.com/openai/v1/audio/transcriptions"
        assert req.headers["authorization"] == "Bearer groq-dummy-test"
        body = await req.aread()
        assert b"verbose_json" in body and b"timestamp_granularities[]" in body
        assert b"whisper-large-v3" in body and b"turbo" not in body
        assert b'filename="chunk.wav"' in body and b"RIFF" in body
        assert b'name="language"\r\n\r\nzh' in body and len(body) < 34000
        calls.append(len(body))
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "7"})
        return httpx.Response(200, json={"language": "zh", "segments": [
            {"start": 0.12, "end": 1.2, "text": f"片段 {len(calls)-1}"}
        ]})
    transport(monkeypatch, respond)
    wait = AsyncMock()
    monkeypatch.setattr(cloud.asyncio, "sleep", wait)
    out = await recognition.transcribe_audio(
        str(audio), language="zh-CN", model="whisper-large-v3", output_dir=tmp_path / "out",
        progress_callback=progress.append,
    )
    assert len(calls) == 4
    wait.assert_awaited_once_with(7)
    assert [s["start"] for s in out["segments"]] == [.12, 1.12, 2.12]
    assert [s["end"] for s in out["segments"]] == [1, 2, 3]
    assert out["timestamp_source"] == "api_segments"
    assert "00:00:02,120 --> 00:00:03,000" in out["srt"]
    assert progress[-1]["progress"] == 1
    assert not list((tmp_path / "workspace" / "tmp" / "cloud-asr").iterdir())


@pytest.mark.asyncio
async def test_siliconflow_failed_slice_stops_and_resumes_without_reupload(audio, monkeypatch, tmp_path):
    calls = []
    async def respond(req):
        assert req.url.host == "api.siliconflow.cn"
        assert req.headers["authorization"] == "Bearer sf-dummy-test"
        body = await req.aread()
        assert b"TeleAI/TeleSpeechASR" in body
        assert b"verbose_json" not in body and b'name="language"' not in body
        calls.append(len(body))
        if len(calls) == 2:
            return httpx.Response(401, text="private upstream error")
        return httpx.Response(200, json={"text": f"文字{len(calls)}"})
    transport(monkeypatch, respond)
    directory = tmp_path / "out"
    checkpoint = directory / ".cloud-asr-checkpoint.json"
    async def request():
        return await recognition.transcribe_audio(
            str(audio), provider="siliconflow", language="zh", model="TeleAI/TeleSpeechASR",
            output_dir=directory,
        )
    with pytest.raises(RuntimeError, match="2/3.*401") as failure:
        await request()
    assert "private upstream" not in str(failure.value)
    assert not list(directory.glob("*.srt"))
    saved = checkpoint.read_text(encoding="utf-8")
    assert json.loads(saved)["completed"] == 1
    assert "dummy-test" not in saved and "Authorization" not in saved
    result = await request()
    assert len(calls) == 4
    assert [row["text"] for row in result["segments"]] == ["文字1", "文字3", "文字4"]
    assert not checkpoint.exists()
    assert result["timestamp_source"] == "chunk"


@pytest.mark.asyncio
async def test_timestamp_source_reflects_actual_responses_across_resume(audio, monkeypatch, tmp_path):
    results = iter([
        httpx.Response(200, json={"segments": [{"start": .2, "end": .9, "text": "有时间码"}]}),
        httpx.Response(403),
        httpx.Response(200, json={"text": "只有片段时间"}),
        httpx.Response(200, json={"text": ""}),
    ])
    transport(monkeypatch, lambda _: next(results))

    async def request():
        return await recognition.transcribe_audio(
            str(audio), provider="siliconflow", output_dir=tmp_path,
        )

    with pytest.raises(RuntimeError, match="403"):
        await request()
    checkpoint = json.loads((tmp_path / ".cloud-asr-checkpoint.json").read_text(encoding="utf-8"))
    assert checkpoint["timestamp_source"] == "api_segments"
    result = await request()
    assert result["timestamp_source"] == "mixed"
    assert [row["start"] for row in result["segments"]] == [.2, 1]


@pytest.mark.asyncio
async def test_cloud_cancel_stops_upload_and_cleans_wav(audio, monkeypatch, tmp_path):
    requested = asyncio.Event()
    async def respond(req):
        requested.set()
        await asyncio.Event().wait()
    transport(monkeypatch, respond)
    run = asyncio.create_task(recognition.transcribe_audio(str(audio), output_dir=tmp_path))
    await asyncio.wait_for(requested.wait(), timeout=30)
    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run
    assert not list((tmp_path / "workspace" / "tmp" / "cloud-asr").iterdir())


def test_builtin_keys_do_not_leak_between_bindings_and_asr_models_are_checked():
    rt = settings.RuntimeSettings(
        asr_provider="groq", groq_api_key="g-token", siliconflow_api_key="sf-token",
        runtime_model_bindings={"asr": {"provider_id": "groq", "model_id": "whisper-large-v3", "capability": "asr"}},
    )
    groq = resolve_asr_binding(rt, {"api_flow": True})
    assert groq.provider == "groq" and groq.model == "whisper-large-v3" and groq.api_key == "g-token"
    assert groq.configured and cloud._upload_limits(groq)[0] == 300
    sf = resolve_asr_binding(rt, {"asr_provider": "siliconflow"})
    assert sf.api_key == "sf-token" and sf.model == "FunAudioLLM/SenseVoiceSmall"
    assert cloud._upload_limits(sf)[0] == 30
    assert "groq_api_key" in settings_api._SECRET_FIELDS
    assert not resolve_asr_binding(settings.RuntimeSettings(asr_provider="groq")).configured
    assert not resolve_asr_binding(settings.RuntimeSettings(
        asr_provider="groq", providers=[{
            "id": "groq", "name": "Groq", "provider_type": "openai_compatible",
            "api_base": "https://api.groq.com/openai/v1", "api_key": "",
            "models": [{"model_id": "whisper-large-v3-turbo", "model_type": "asr", "capabilities": ["asr"]}],
        }],
    )).configured


def test_custom_openai_compatible_asr_uses_its_own_endpoint(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "SETTINGS_FILE", tmp_path / "config.json")
    monkeypatch.setattr(settings, "_runtime_settings", settings.RuntimeSettings(
        data_root=str(tmp_path / "library"), audio_processing_flow="asr",
    ))
    settings.patch_runtime_settings({
        "providers": [{
            "id": "my-speech", "name": "Speech", "provider_type": "openai_compatible",
            "api_base": "https://speech.example/v1", "api_key": "only-my-speech",
            "models": [{"model_id": "whisper", "model_type": "asr", "capabilities": ["asr"],
                        "endpoint_path": "/speech", "default_params": {"max_file_mb": 1}}],
        }],
        "runtime_model_bindings": {"asr": {"provider_id": "my-speech", "model_id": "whisper", "capability": "asr"}},
    })
    rt = settings._load_settings_from_file()
    bound = resolve_asr_binding(rt)
    assert bound.configured and bound.provider == "my-speech"
    assert bound.api_key == "only-my-speech" and bound.request_kwargs["endpoint"] == "https://speech.example/v1/speech"
    assert cloud._upload_limits(bound)[1] == 1_000_000


def test_cloud_asr_invalid_timestamp_and_incomplete_result_are_not_silently_kept():
    for payload in ({}, {"segments": [{"text": "bad", "start": 9, "end": 1}]},
                    {"segments": [{"text": "bad", "start": float("nan"), "end": 2}]}):
        with pytest.raises(ValueError):
            cloud._segments(payload, AudioChunk(0, 5))


def test_api_flow_takes_precedence_over_local_moss():
    rt = settings.RuntimeSettings(
        audio_processing_flow="moss", asr_provider="groq", groq_api_key="groq-token",
    )
    selected = resolve_asr_binding(rt, {"api_flow": True})
    assert selected.provider == "groq"
    assert not selected.diarize
    assert resolve_asr_binding(rt).provider == "moss_cpp"


def test_cloud_resume_ignores_corrupt_or_out_of_range_cues():
    chunks = [AudioChunk(0, 5), AudioChunk(5, 10)]
    inputs = {"provider": "groq"}
    saved = {"inputs": inputs, "segments": [{"start": 0, "end": 5, "text": "有声"}], "completed": 1}
    assert cloud._restorable(saved, inputs, chunks)
    assert cloud._restorable({**saved, "segments": []}, inputs, chunks)  # silence
    for change in (
        {"segments": [None]}, {"segments": [{"text": ""}]}, {"language": []},
        {"segments": [{"start": 0, "end": 6, "text": "越界"}]}, {"completed": 3},
        {"segments": [{"start": "0", "end": 5, "text": "无效"}]}, {"completed": True},
    ):
        assert not cloud._restorable({**saved, **change}, inputs, chunks)


@pytest.mark.asyncio
async def test_groq_automatic_language_omits_hint_and_uses_detected_language(audio, monkeypatch):
    async def respond(req):
        assert b'name="language"' not in await req.aread()
        return httpx.Response(200, json={"text": "自动识别", "language": "zh"})
    transport(monkeypatch, respond)
    out = await recognition.transcribe_audio(str(audio), language="auto")
    assert out["language"] == "zh"
