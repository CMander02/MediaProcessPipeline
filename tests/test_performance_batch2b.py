"""Regression tests for Batch 2B VRAM-aware residency and sherpa-onnx in-memory batching."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import soundfile as sf

from app.core import compute_device, queue as queue_module
from app.services.recognition import alignment, llama_cpp_asr, sherpa_onnx_asr
from app.services.recognition.chunking import ASRChunker, AudioChunk


def test_queue_residency_keeps_models_on_high_vram_and_releases_on_low_vram(monkeypatch):
    released = {"asr": 0, "llm": 0, "uvr": 0}
    monkeypatch.setattr("app.services.recognition.release_asr_models", lambda: released.__setitem__("asr", released["asr"] + 1))
    monkeypatch.setattr("app.services.analysis.local_llm_runtime.release_local_llm_runtime", lambda: released.__setitem__("llm", released["llm"] + 1))
    monkeypatch.setattr("app.services.preprocessing.uvr.release_uvr_service", lambda: released.__setitem__("uvr", released["uvr"] + 1))
    monkeypatch.setattr(
        "app.services.preprocessing.uvr.get_uvr_service",
        lambda: SimpleNamespace(_separator=None),
    )

    high_vram = compute_device.ComputeCapabilities(cuda_available=True, torch_cuda_available=True, cuda_vram_bytes=24 * 1024**3)
    monkeypatch.setattr(compute_device, "detect_compute_capabilities", lambda: high_vram)
    queue_module._release_transcription_models()
    queue_module._release_local_llm_runtime()
    queue_module._flush_gpu_models()
    assert released["asr"] == 0
    assert released["llm"] == 0

    # Force release must always unload regardless of VRAM budget.
    queue_module._flush_gpu_models(force=True)
    assert released["asr"] == 1
    assert released["llm"] == 1

    # Low VRAM (8 GiB) still releases across stage transitions.
    low_vram = compute_device.ComputeCapabilities(cuda_available=True, torch_cuda_available=True, cuda_vram_bytes=8 * 1024**3)
    monkeypatch.setattr(compute_device, "detect_compute_capabilities", lambda: low_vram)
    queue_module._release_transcription_models()
    queue_module._release_local_llm_runtime()
    assert released["asr"] == 2
    assert released["llm"] == 2


def test_llama_cpp_asr_keeps_server_and_aligner_resident_on_high_vram(tmp_path, monkeypatch):
    audio = tmp_path / "sample.wav"
    sf.write(audio, np.zeros(32000, dtype=np.float32), 16000, subtype="PCM_16")
    model = tmp_path / "qwen-asr.gguf"
    mmproj = tmp_path / "mmproj.gguf"
    model.write_bytes(b"g")
    mmproj.write_bytes(b"m")

    high_vram = compute_device.ComputeCapabilities(cuda_available=True, torch_cuda_available=True, cuda_vram_bytes=24 * 1024**3)
    monkeypatch.setattr(llama_cpp_asr, "detect_compute_capabilities", lambda: high_vram)
    monkeypatch.setattr(llama_cpp_asr, "validate_llama_asr_config", lambda _cfg: "")
    monkeypatch.setattr(
        ASRChunker,
        "sherpa_vad_chunks",
        lambda self, path, **kwargs: [AudioChunk(0.0, 1.0), AudioChunk(1.0, 2.0)],
    )

    runtime_calls = {"stopped": 0, "ensure_cfg": None}

    class _FakeRuntime:
        def ensure(self, cfg):
            runtime_calls["ensure_cfg"] = dict(cfg)
            return "http://127.0.0.1:19999"

        def stop(self):
            runtime_calls["stopped"] += 1

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json):
            return SimpleNamespace(
                raise_for_status=lambda: None,
                json=lambda: {"choices": [{"finish_reason": "stop", "message": {"content": "language Chinese<asr_text>你好。"}}]},
            )

    monkeypatch.setattr(llama_cpp_asr.httpx, "Client", _FakeClient)

    align_calls = {"batch": 0, "released": 0}

    class _FakeAligner:
        def align_batch(self, audios, texts, language, **kwargs):
            align_calls["batch"] += 1
            return [[{"text": text, "start": 0.1, "end": 0.9}] for text in texts]

        def release(self):
            align_calls["released"] += 1

    monkeypatch.setattr(alignment, "get_qwen_forced_aligner", lambda: _FakeAligner())

    svc = llama_cpp_asr.LlamaCppASRService()
    svc.runtime = _FakeRuntime()
    result = svc.transcribe(
        str(audio),
        runtime_config={
            "binary_path": "llama-server",
            "model_path": str(model),
            "mmproj_path": str(mmproj),
            "device": "cuda",
            "timestamp_mode": "qwen_forced",
            "aligner_model_path": str(tmp_path),
            "vad_model_path": str(tmp_path / "vad.onnx"),
        },
    )

    assert len(result["segments"]) == 2
    assert runtime_calls["ensure_cfg"]["keepalive_sec"] == 600.0
    assert runtime_calls["ensure_cfg"]["ctx"] == 2048
    assert runtime_calls["stopped"] == 0
    assert align_calls["batch"] == 1
    assert align_calls["released"] == 0


def test_sherpa_onnx_asr_uses_in_memory_slicing_and_decode_streams_batching(tmp_path, monkeypatch):
    audio = tmp_path / "sample.wav"
    sf.write(audio, np.linspace(-0.2, 0.2, 16000 * 6, dtype=np.float32), 16000, subtype="PCM_16")

    fake_spec = SimpleNamespace(
        id="sensevoice-small-int8",
        family="sensevoice",
        supports_hotwords=False,
        supports_native_timestamps=False,
        defaults={},
    )
    monkeypatch.setattr(sherpa_onnx_asr, "resolve_model", lambda *_args, **_kwargs: fake_spec)

    batch_calls: list[int] = []

    class _FakeStream:
        def __init__(self):
            self.samples = None
            self.result = SimpleNamespace(text="", lang="zh", emotion="", event="")

        def has_option(self, _name):
            return False

        def accept_waveform(self, sr, mono):
            assert sr == 16000
            self.samples = mono

    class _FakeRecognizer:
        def create_stream(self):
            return _FakeStream()

        def decode_streams(self, streams):
            batch_calls.append(len(streams))
            for idx, s in enumerate(streams):
                s.result = SimpleNamespace(text=f"段落{idx + 1}", lang="zh", emotion="", event="")

        def decode_stream(self, _stream):
            raise AssertionError("decode_stream should not be called when decode_streams succeeds")

    monkeypatch.setattr(
        sherpa_onnx_asr,
        "get_sherpa_runtime",
        lambda: SimpleNamespace(
            get=lambda _spec, _opts: (_FakeRecognizer(), SimpleNamespace(provider="cpu", version="1.13.4"))
        ),
    )
    monkeypatch.setattr(
        ASRChunker,
        "export_wav",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("export_wav must not be called")),
    )

    svc = sherpa_onnx_asr.SherpaOnnxASRService()
    result = svc.transcribe(
        str(audio),
        chunk_strategy="fixed",
        runtime_config={
            "model_id": "sensevoice-small-int8",
            "device": "cpu",
            "chunk_strategy": "fixed",
            "max_chunk_sec": 2.0,
            "timestamp_mode": "vad",
        },
    )

    assert batch_calls == [3]
    assert [seg["text"] for seg in result["segments"]] == ["段落1", "段落2", "段落3"]
