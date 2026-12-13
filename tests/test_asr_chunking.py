import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.services.recognition.chunking import ASRChunker, AudioChunk  # noqa: E402


def test_explicit_silero_onnx_can_fail_without_fixed_chunk_fallback(monkeypatch, tmp_path):
    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"wav")
    chunker = ASRChunker(silero_onnx_model_path="model.onnx")

    def fail(*args, **kwargs):
        raise RuntimeError("onnxruntime missing")

    monkeypatch.setattr(chunker, "_silero_onnx_chunks", fail)
    monkeypatch.setattr(
        chunker,
        "fixed_chunks",
        lambda *args, **kwargs: [AudioChunk(0.0, 30.0)],
    )

    with pytest.raises(RuntimeError, match="onnxruntime missing"):
        chunker.chunks(audio, strategy="silero_onnx", allow_fallback=False)

    assert chunker.chunks(audio, strategy="auto", allow_fallback=True) == [
        AudioChunk(0.0, 30.0)
    ]


def test_long_pcm_is_disk_backed_and_chunk_slices_share_storage(tmp_path, monkeypatch):
    import gc
    import shutil
    import wave
    import numpy as np
    from app.core.paths import get_workspace_paths
    from app.services.recognition import pcm

    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg required")
    path = tmp_path / "长音频.wav"
    with wave.open(str(path), "wb") as stream:
        stream.setframerate(48000)
        stream.setsampwidth(2)
        stream.setnchannels(2)
        stream.writeframes(b"\x01\x10" * (48000 * 2 * 2))
    workspace = get_workspace_paths(tmp_path)
    monkeypatch.setattr(pcm, "get_workspace_paths", lambda: workspace)
    monkeypatch.setattr(pcm, "_IN_MEMORY_SECONDS", 1)
    samples = pcm.load_mono_16k(path)
    assert isinstance(samples, np.memmap)
    assert len(samples) == 32000
    assert np.shares_memory(samples, samples[16000:])
    assert samples[0] > 0
    del samples
    gc.collect()
    assert not list(workspace.temporary("asr-pcm").iterdir())


def test_minimal_install_decodes_without_optional_soundfile(tmp_path, monkeypatch):
    import shutil
    import wave

    from app.services.recognition import pcm

    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg required")
    path = tmp_path / "语音.wav"
    with wave.open(str(path), "wb") as stream:
        stream.setframerate(16000)
        stream.setsampwidth(2)
        stream.setnchannels(1)
        stream.writeframes(b"\x01\x10" * 16000)
    monkeypatch.setitem(sys.modules, "soundfile", None)
    samples = pcm.load_mono_16k(path)
    assert len(samples) == 16000
    assert samples[0] > 0
