"""Regression tests for Batch 2A compute probe caching and Qwen3 ForcedAligner batch inference."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from app.core import compute_device
from app.services.recognition import alignment


def test_detect_compute_capabilities_caches_probe_within_process(monkeypatch):
    compute_device.clear_compute_capabilities_cache()
    probe_calls = 0

    def fake_run(args, **kwargs):
        nonlocal probe_calls
        probe_calls += 1
        return SimpleNamespace(returncode=0, stdout='["CPUExecutionProvider"]')

    fake_modules = {
        "torch": SimpleNamespace(
            cuda=SimpleNamespace(
                is_available=lambda: True,
                get_device_properties=lambda idx: SimpleNamespace(total_memory=24 * 1024**3),
            ),
            backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: False)),
        ),
        "sherpa_onnx": SimpleNamespace(__version__="1.13.4"),
        "psutil": SimpleNamespace(virtual_memory=lambda: SimpleNamespace(total=64 * 1024**3)),
    }
    monkeypatch.setattr(compute_device, "importlib", SimpleNamespace(import_module=lambda name: fake_modules[name]))
    monkeypatch.setattr(compute_device, "sys", SimpleNamespace(platform="win32", executable="python"))
    monkeypatch.setattr(compute_device, "platform", SimpleNamespace(system=lambda: "Windows", machine=lambda: "AMD64"))
    monkeypatch.setattr(compute_device.subprocess, "run", fake_run)

    first = compute_device.detect_compute_capabilities()
    for _ in range(50):
        again = compute_device.detect_compute_capabilities()
        assert again == first
    assert probe_calls == 1
    assert first.cuda_vram_bytes == 24 * 1024**3
    assert compute_device.supports_model_residency(first) is True
    compute_device.clear_compute_capabilities_cache()


def test_forced_aligner_align_batch_uses_in_memory_batches_without_reprobing(tmp_path, monkeypatch):
    runtime = alignment.QwenForcedAlignerRuntime()
    detect_calls = 0

    def fake_detect():
        nonlocal detect_calls
        detect_calls += 1
        return compute_device.ComputeCapabilities(cuda_available=True, torch_cuda_available=True)

    monkeypatch.setattr(alignment, "detect_compute_capabilities", fake_detect)

    batch_sizes: list[int] = []

    class _FakeAligner:
        def align(self, audio, text, language):
            assert isinstance(audio, list)
            assert isinstance(text, list)
            assert isinstance(language, list)
            assert all(isinstance(item, tuple) and item[1] == 16000 for item in audio)
            batch_sizes.append(len(audio))
            return [
                [SimpleNamespace(text=t.rstrip("。"), start_time=0.1, end_time=0.9)]
                for t in text
            ]

    runtime._aligner = _FakeAligner()
    runtime._key = (str(tmp_path.resolve()), "cuda")
    runtime._requested_key = (str(tmp_path.resolve()), "auto")

    audios = [(np.zeros(16000, dtype=np.float32), 16000) for _ in range(35)]
    texts = [f"第{i}句。" for i in range(35)]
    progress_events: list[tuple[int, int]] = []

    results = runtime.align_batch(
        audios,
        texts,
        "zh",
        model_path=tmp_path,
        device="auto",
        batch_size=16,
        progress_callback=lambda done, total: progress_events.append((done, total)),
    )

    assert detect_calls == 0
    assert batch_sizes == [16, 16, 3]
    assert len(results) == 35
    assert results[0] == [{"text": "第0句。", "start": 0.1, "end": 0.9}]
    assert progress_events == [(16, 35), (32, 35), (35, 35)]
