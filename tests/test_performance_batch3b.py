"""Regression tests for Batch 3B speaker window parallelism and UVR5 speedup/gating."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import numpy as np
import pytest
import soundfile as sf
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.core import settings as settings_mod  # noqa: E402
from app.core.settings import RuntimeSettings  # noqa: E402
from app.services.analysis import llm as llm_mod  # noqa: E402
from app.services.analysis import speaker_identity, speaker_review  # noqa: E402
from app.services.analysis.long_text import record_windows  # noqa: E402
from app.services.preprocessing import uvr as uvr_mod  # noqa: E402
from app.services.preprocessing.uvr import UVRService, detect_background_music  # noqa: E402


@pytest.mark.asyncio
async def test_record_windows_runs_planned_batches_in_parallel_and_preserves_order():
    rows = [{"index": i, "text": f"cue-{i}"} for i in range(1, 25)]
    active = peak = 0

    async def call(prompt):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.015)
        active -= 1
        return prompt

    yielded_ids: list[list[int]] = []
    async for targets, _visible, _response in record_windows(
        rows,
        lambda t, v: json.dumps([r["index"] for r in t]),
        call,
        budget=4096,
        chunk_size=4,
        overlap=1,
        concurrency=4,
    ):
        yielded_ids.append([r["index"] for r in targets])

    assert peak == 4
    assert yielded_ids == [
        [1, 2, 3, 4],
        [5, 6, 7, 8],
        [9, 10, 11, 12],
        [13, 14, 15, 16],
        [17, 18, 19, 20],
        [21, 22, 23, 24],
    ]


@pytest.mark.asyncio
async def test_record_windows_parallel_falls_back_on_length_overflow_and_skips():
    rows = [{"index": i, "text": "x" * 60} for i in range(1, 13)]

    async def call(prompt):
        ids = json.loads(prompt)
        if 5 in ids and len(ids) > 2:
            raise RuntimeError("模型输出被截断")
        return json.dumps(ids)

    seen: list[int] = []
    async for targets, _visible, response in record_windows(
        rows,
        lambda t, v: json.dumps([r["index"] for r in t]),
        call,
        budget=4096,
        chunk_size=4,
        overlap=0,
        skip_indexes={1, 2},
        concurrency=3,
    ):
        assert json.loads(response) == [r["index"] for r in targets]
        seen.extend(r["index"] for r in targets)

    assert seen == list(range(3, 13))


@pytest.mark.asyncio
async def test_speaker_review_and_identity_use_parallel_windows_for_local_llama_cpp(monkeypatch):
    srt = "\n\n".join(
        f"{i}\n00:00:{i:02d},000 --> 00:00:{i + 1:02d},000\n[SPEAKER_{i % 2:02d}] 第{i}句内容。"
        for i in range(1, 97)
    ) + "\n"
    rt = RuntimeSettings(
        llm_provider="local",
        polish_provider="local",
        local_llm_engine="llama_cpp",
        local_llm_model_path="model.gguf",
        local_llm_concurrency=8,
    )
    monkeypatch.setattr(settings_mod, "_runtime_settings", rt)

    active = peak = 0

    async def fake_call(prompt, **kwargs):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.015)
        active -= 1
        if kwargs.get("stage") == "speaker_review":
            return "[]"
        return '{"mappings": []}'

    monkeypatch.setattr(llm_mod, "get_llm_service", lambda: SimpleNamespace(_call=fake_call))

    report = await speaker_review.review_speakers(srt)
    assert report["status"] == "completed"
    assert peak == 4

    # Also check speaker_identity with 320 cues (4 chunks of 80).
    long_srt = "\n\n".join(
        f"{i}\n00:00:00,000 --> 00:00:01,000\n[SPEAKER_{i % 2:02d}] 内容 {i}。"
        for i in range(1, 321)
    ) + "\n"
    active = peak = 0
    id_report = await speaker_identity.infer_speaker_names(long_srt)
    assert id_report["status"] == "completed"
    assert peak == 4


def test_uvr_mdx_batch_size_uses_configured_value_on_cuda_and_1_on_cpu(tmp_path, monkeypatch):
    model_dir = tmp_path / "models"
    mdx_dir = model_dir / "MDX_Net_Models"
    mdx_dir.mkdir(parents=True)
    (mdx_dir / "UVR-MDX-NET-Inst_HQ_3.onnx").write_bytes(b"fake")

    created: list[dict] = []

    class FakeSeparator:
        def __init__(self, **kwargs):
            created.append(kwargs)

        def load_model(self, model_name: str) -> None:
            self.model_name = model_name

    separator_module = ModuleType("audio_separator.separator")
    separator_module.Separator = FakeSeparator
    package_module = ModuleType("audio_separator")
    package_module.separator = separator_module
    monkeypatch.setitem(sys.modules, "audio_separator", package_module)
    monkeypatch.setitem(sys.modules, "audio_separator.separator", separator_module)
    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(
            cuda=SimpleNamespace(is_available=lambda: True),
            device=lambda name: SimpleNamespace(type=name),
        ),
    )
    monkeypatch.setattr(uvr_mod, "_available_onnx_providers", lambda: ["CUDAExecutionProvider"])
    monkeypatch.setattr(uvr_mod, "resolve_compute_device", lambda dev, *_a, **_kw: dev)

    service = UVRService()
    cuda_rt = SimpleNamespace(
        uvr_model="UVR-MDX-NET-Inst_HQ_3",
        uvr_model_dir=str(model_dir),
        uvr_device="cuda",
        uvr_chunk_duration_sec=300.0,
        uvr_mdx_segment_size=256,
        uvr_mdx_batch_size=4,
    )
    service._ensure_init(cuda_rt)
    assert created[0]["mdx_params"]["batch_size"] == 4

    # Same settings hit cache.
    service._ensure_init(cuda_rt)
    assert len(created) == 1

    # Changing batch size reloads separator.
    cuda_rt.uvr_mdx_batch_size = 8
    service._ensure_init(cuda_rt)
    assert len(created) == 2
    assert created[1]["mdx_params"]["batch_size"] == 8

    # CPU always forces batch_size=1.
    cpu_rt = SimpleNamespace(**{**cuda_rt.__dict__, "uvr_device": "cpu"})
    service._ensure_init(cpu_rt)
    assert created[2]["mdx_params"]["batch_size"] == 1

    service.release()
    assert service._current_mdx_batch_size is None


def test_uvr_batch_size_and_auto_gate_settings_validation():
    defaults = RuntimeSettings()
    assert defaults.uvr_mdx_batch_size == 4
    assert defaults.uvr_auto_gate_bgm is True
    for bad in (0, -1, 17):
        with pytest.raises(ValidationError):
            RuntimeSettings(uvr_mdx_batch_size=bad)


def test_detect_background_music_distinguishes_clean_speech_from_bgm(tmp_path):
    sr = 16000
    duration = 16.0
    t = np.arange(int(sr * duration), dtype=np.float32) / sr

    # Synthetic clean speech: center-panned vocal formants (300Hz + 900Hz) active
    # in 1.2s speech bursts separated by 0.6s quiet pauses.
    envelope = ((t % 1.8) < 1.2).astype(np.float32)
    speech_mono = 0.25 * envelope * (
        0.7 * np.sin(2 * np.pi * 300.0 * t) + 0.3 * np.sin(2 * np.pi * 900.0 * t)
    )
    clean_wav = tmp_path / "clean_speech.wav"
    sf.write(clean_wav, np.column_stack([speech_mono, speech_mono]), sr)

    has_bgm, metrics = detect_background_music(clean_wav)
    assert has_bgm is False
    assert metrics["reason"] == "clean_speech"
    assert metrics["pause_energy_ratio"] < 0.10

    # Speech + continuous BGM (bass + wide stereo accompaniment filling pauses).
    bgm_left = 0.09 * np.sin(2 * np.pi * 65.0 * t) + 0.06 * np.sin(2 * np.pi * 440.0 * t)
    bgm_right = 0.09 * np.sin(2 * np.pi * 65.0 * t) + 0.06 * np.sin(2 * np.pi * 554.0 * t)
    bgm_wav = tmp_path / "speech_with_bgm.wav"
    sf.write(bgm_wav, np.column_stack([speech_mono + bgm_left, speech_mono + bgm_right]), sr)

    has_bgm_2, metrics_2 = detect_background_music(bgm_wav)
    assert has_bgm_2 is True
    assert metrics_2["reason"] == "bgm_detected"

    # Short clips (<10s) and unreadable files conservatively keep UVR enabled.
    short_wav = tmp_path / "short.wav"
    sf.write(short_wav, speech_mono[: sr * 4], sr)
    assert detect_background_music(short_wav)[0] is True

    bad_file = tmp_path / "corrupt.mp3"
    bad_file.write_bytes(b"not audio")
    assert detect_background_music(bad_file)[0] is True


@pytest.mark.asyncio
async def test_transcription_bgm_gate_skips_uvr_on_clean_speech(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock
    from app.core.pipeline_steps import transcription as tx_mod

    sr = 16000
    t = np.arange(int(sr * 16.0), dtype=np.float32) / sr
    envelope = ((t % 1.8) < 1.2).astype(np.float32)
    clean_speech = 0.25 * envelope * (
        0.7 * np.sin(2 * np.pi * 300.0 * t) + 0.3 * np.sin(2 * np.pi * 900.0 * t)
    )
    wav_path = tmp_path / "clean_interview.wav"
    sf.write(wav_path, np.column_stack([clean_speech, clean_speech]), sr)

    events: list[str] = []
    monkeypatch.setattr(
        tx_mod,
        "_emit_timeline_event",
        AsyncMock(side_effect=lambda _task, name, **_kw: events.append(name)),
    )
    ctx = SimpleNamespace(
        task=SimpleNamespace(id="t-bgm", options={}),
        audio_path=str(wav_path),
        vocals_path=None,
        metadata=SimpleNamespace(extra={}),
    )

    skipped = await tx_mod._skip_uvr_if_clean_speech(ctx)
    assert skipped is True
    assert ctx.vocals_path == str(wav_path)
    assert ctx.metadata.extra["uvr_bgm_gate"]["has_bgm"] is False
    assert events == ["uvr.skipped_clean_speech"]

