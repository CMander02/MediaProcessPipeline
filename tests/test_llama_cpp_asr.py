import base64
import io
from pathlib import Path
import struct
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services.recognition import llama_cpp_asr as module
from app.core.model_router import resolve_asr_binding
from app.core.settings import RuntimeSettings
from app.core.compute_device import ComputeCapabilities


@pytest.fixture
def config(tmp_path):
    values = {"device": "cuda", "parallel": 2, "chunk_strategy": "fixed", "max_chunk_sec": 1, "timestamp_mode": "vad"}
    for key in ("model_path", "mmproj_path", "binary_path"):
        path = tmp_path / key
        path.write_bytes(b"test")
        values[key] = str(path)
    return values


@pytest.fixture
def service(monkeypatch, config, tmp_path):
    monkeypatch.setattr(
        module, "detect_host_capabilities", lambda: ComputeCapabilities(cuda_available=True),
    )
    monkeypatch.setattr(module, "start_aligner_import", lambda: None)
    svc = module.LlamaCppASRService()
    runtime = SimpleNamespace(config=None, stopped=False)
    def ensure(value):
        runtime.config = value
        return "http://localhost:19000"
    svc.runtime = SimpleNamespace(ensure=ensure, stop=lambda: setattr(runtime, "stopped", True))
    samples = np.concatenate([np.full(16000, x, dtype=np.float32) for x in (0.1, 0.2, 0.3)])
    calls = []
    def decode(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout=samples.tobytes(), stderr=b"")
    monkeypatch.setattr("subprocess.run", decode)
    audio = tmp_path / "音频 🎧.wav"
    audio.write_bytes(b"input")
    return svc, audio, runtime, calls


def mock_client(monkeypatch, *, fail=False, truncate_above=None, texts=None):
    texts = texts or {}
    state = SimpleNamespace(active=0, peak=0, payloads=[], finished=[], durations=[])
    lock = threading.Lock()
    class Client:
        def __init__(self, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def post(self, path, json):
            audio = json["messages"][1]["content"][0]["input_audio"]["data"]
            wave, sr = sf.read(io.BytesIO(base64.b64decode(audio)))
            assert sr == 16000
            index = round(float(wave[0]) * 10)
            with lock:
                state.active += 1
                state.peak = max(state.peak, state.active)
                state.payloads.append(json)
                state.durations.append(len(wave) / sr)
            time.sleep(0.08 if index == 1 else 0.01)
            with lock:
                state.active -= 1
                state.finished.append(index)
            truncated = (fail and index == 2) or (truncate_above is not None and len(wave) / sr > truncate_above)
            text = texts.get(index, f"片段{index}。")
            choice = {"finish_reason": "length" if truncated else "stop",
                      "message": {"content": f"language Chinese<asr_text>{text}"}}
            return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"choices": [choice]})
    monkeypatch.setattr(module.httpx, "Client", Client)
    return state


def test_parallel_asr_decodes_once_orders_results_and_releases(monkeypatch, service, config):
    svc, audio, runtime, calls = service
    requests = mock_client(monkeypatch)
    updates = []
    result = svc.transcribe(str(audio), runtime_config=config, hotwords=["Agentic RL"], progress_callback=updates.append)
    assert requests.peak == 2
    assert requests.finished[0] == 2
    assert [s["text"] for s in result["segments"]] == ["片段1。", "片段2。", "片段3。"]
    assert [(s["start"], s["end"]) for s in result["segments"]] == [(0, 1), (1, 2), (2, 3)]
    assert len(calls) == 1
    assert runtime.stopped
    assert runtime.config["cache_type"] == "f16"
    assert runtime.config["parallel"] == 2
    assert requests.payloads[0]["messages"][0]["content"] == "Agentic RL"
    assert updates[-1]["progress"] == 1
    assert "00:00:02,000 --> 00:00:03,000" in svc.to_srt(svc.to_segments(result))


def test_length_limit_fails_task_and_releases_runtime(monkeypatch, service, config):
    svc, audio, runtime, _ = service
    mock_client(monkeypatch, fail=True)
    with pytest.raises(RuntimeError, match="output token limit"):
        svc.transcribe(str(audio), runtime_config=config)
    assert runtime.stopped


@pytest.mark.parametrize("maximum, duration, expected_times, requests_count", [
    (2, 4, [(0, 1), (1, 2), (2, 3), (3, 4)], 6),
    (3, 3, [(0, 1.5), (1.5, 3)], 3),
    (8, 8, [(i, i + 1) for i in range(8)], 15),
])
def test_length_limit_retries_shorter_audio_with_ordered_timestamps(
    monkeypatch, service, config, maximum, duration, expected_times, requests_count,
):
    svc, audio, runtime, _ = service
    samples = np.concatenate([np.full(16000, (i + 1) / 10, dtype=np.float32) for i in range(duration)])
    monkeypatch.setattr("subprocess.run", lambda *a, **kw: SimpleNamespace(
        returncode=0, stdout=samples.tobytes(), stderr=b"",
    ))
    config.update(max_chunk_sec=maximum)
    requests = mock_client(monkeypatch, truncate_above=1.5)
    updates = []
    result = svc.transcribe(str(audio), runtime_config=config, progress_callback=updates.append)
    assert [(s["start"], s["end"]) for s in result["segments"]] == expected_times
    assert [s["text"] for s in result["segments"]] == [f"片段{int(start) + 1}。" for start, _ in expected_times]
    assert len(requests.payloads) == requests_count
    assert requests.peak <= config["parallel"]
    assert all(p["max_tokens"] == 512 for p in requests.payloads)
    assert updates[-1]["progress"] == 1
    assert runtime.stopped


def test_length_limit_retries_are_bounded_and_fail_without_partial_success(monkeypatch, service, config):
    svc, audio, runtime, _ = service
    config.update(max_chunk_sec=3, parallel=1)
    requests = mock_client(monkeypatch, truncate_above=0)
    with pytest.raises(RuntimeError, match=r"output token limit at 0.000-1.500s"):
        svc.transcribe(str(audio), runtime_config=config)
    assert requests.durations == [3, 1.5]
    assert runtime.stopped


def test_length_limit_retries_only_failed_vad_interval(monkeypatch, service, config):
    svc, audio, runtime, calls = service
    config.update(chunk_strategy="vad", vad_model_path="test-vad")
    monkeypatch.setattr(module.ASRChunker, "sherpa_vad_chunks", lambda *a, **kw: [
        module.AudioChunk(0, 1), module.AudioChunk(1, 3),
    ])
    requests = mock_client(monkeypatch, truncate_above=1.5)
    result = svc.transcribe(str(audio), runtime_config=config)
    assert result["segments"] == [
        {"start": 0, "end": 1, "text": "片段1。"},
        {"start": 1, "end": 2, "text": "片段2。"},
        {"start": 2, "end": 3, "text": "片段3。"},
    ]
    assert sorted(requests.durations) == [1, 1, 1, 2]
    assert len(calls) == 1
    assert runtime.stopped


def test_reuses_decoded_samples_for_vad(monkeypatch, service, config):
    svc, audio, _, calls = service
    mock_client(monkeypatch)
    def vad(self, path, *, samples, **kwargs):
        assert len(samples) == 48000
        return [module.AudioChunk(1, 2)]
    monkeypatch.setattr(module.ASRChunker, "sherpa_vad_chunks", vad)
    config.update(chunk_strategy="vad", vad_model_path="test-vad")
    result = svc.transcribe(str(audio), runtime_config=config)
    assert len(calls) == 1
    assert result["timestamp_source"] == "vad"
    assert result["segments"] == [{"start": 1, "end": 2, "text": "片段2。"}]


def test_default_binding_and_explicit_provider_override(config):
    settings = RuntimeSettings(llama_cpp_binary_path=config["binary_path"],
        llama_asr_model_path=config["model_path"], llama_asr_mmproj_path=config["mmproj_path"],
        qwen3_aligner_model_path=str(Path(config["model_path"]).parent))
    binding = resolve_asr_binding(settings)
    assert binding.provider == "llama_cpp"
    assert binding.configured
    assert binding.request_kwargs["parallel"] == 8
    other = resolve_asr_binding(settings, task_options={"asr_provider": "sherpa_onnx"})
    assert other.model == settings.sherpa_model_id


def _gguf_header(**fields):
    data = bytearray(b"GGUF" + struct.pack("<IQQ", 3, 0, len(fields)))
    for key, value in fields.items():
        data += struct.pack("<Q", len(key)) + key.encode() + struct.pack("<II", 4, value)
    return data


@pytest.mark.parametrize("width", [1024, 2048])
def test_asr_dflash_requires_matching_causal_draft(config, tmp_path, width):
    target = Path(config["model_path"])
    target.write_bytes(_gguf_header(**{"qwen3vl.embedding_length": width}))
    draft = tmp_path / "草稿.gguf"
    engine = tmp_path / "dflash-server"
    engine.touch()
    settings = RuntimeSettings(
        llama_cpp_binary_path=config["binary_path"],
        llama_asr_model_path=str(target), llama_asr_mmproj_path=config["mmproj_path"],
        llama_asr_dflash_binary_path=str(engine), asr_timestamp_mode="vad",
    )
    plain = resolve_asr_binding(settings).request_kwargs
    assert plain["binary_path"] == config["binary_path"]
    assert "dflash_model_path" not in plain
    settings.llama_asr_dflash_model_path = str(draft)
    assert "does not exist" in resolve_asr_binding(settings).reason
    fields = {"dflash.embedding_length": width, "dflash.block_size": 8}
    draft.write_bytes(_gguf_header(**fields))
    assert "causal" in resolve_asr_binding(settings).reason
    fields["dflash.asr_causal"] = 1
    draft.write_bytes(_gguf_header(**fields))
    binding = resolve_asr_binding(settings)
    assert binding.configured
    assert binding.request_kwargs["binary_path"] == str(engine)
    assert binding.request_kwargs["dflash_model_path"] == str(draft)
    assert binding.request_kwargs["parallel"] == 8
    assert settings.llama_cpp_binary_path == config["binary_path"]
    fields["dflash.embedding_length"] = 3072 - width
    draft.write_bytes(_gguf_header(**fields))
    assert "must match" in resolve_asr_binding(settings).reason
    settings.llama_asr_dflash_model_path = ""
    assert resolve_asr_binding(settings).request_kwargs == plain


def test_asr_dflash_checks_explicit_binary_and_optional_backend(config, tmp_path):
    values = dict(config, dflash_model_path=config["model_path"])
    assert "dflash_binary_path" in module.validate_llama_asr_config({**values, "binary_path": ""})
    assert "GGUF" in module.validate_llama_asr_config(values)
    values["ggml_backend_path"] = str(tmp_path / "missing.dll")
    assert "ggml_backend_path" in module.validate_llama_asr_config(values)


def test_missing_projector_and_unsupported_native_timestamps(config):
    assert "mmproj_path" in module.validate_llama_asr_config({**config, "mmproj_path": ""})
    assert "timestamps" in module.validate_llama_asr_config({**config, "timestamp_mode": "native"})
    assert "required" in module.validate_llama_asr_config({**config, "timestamp_mode": "qwen_forced"})


def test_parse_asr_scaffolding():
    assert module.parse_asr_text("language English<asr_text>Hello.<|im_end|>") == ("Hello.", "english")
    assert module.parse_asr_text("你好", "zh") == ("你好", "zh")


@pytest.mark.parametrize("mode", [None, "auto", "qwen_forced"])
def test_default_forced_alignment_uses_chunk_audio_and_absolute_offsets(monkeypatch, service, config, mode):
    from app.services.recognition import alignment
    svc, audio, runtime, _ = service
    mock_client(monkeypatch)
    config.pop("timestamp_mode")
    if mode is not None:
        config["timestamp_mode"] = mode
    config["aligner_model_path"] = str(audio.parent)
    aligned_audio = []
    released = []
    def align(path, text, language, **kwargs):
        assert runtime.stopped  # ASR frees GPU memory before loading the aligner.
        samples, sr = sf.read(path)
        aligned_audio.append(round(float(samples[0]) * 10))
        assert sr == 16000 and len(samples) == 16000
        return [{"text": text, "start": 0.2, "end": 0.8}]
    monkeypatch.setattr(alignment, "get_qwen_forced_aligner", lambda: SimpleNamespace(
        align=align, release=lambda: released.append(True)))
    result = svc.transcribe(str(audio), runtime_config=config)
    assert result["timestamp_source"] == "qwen_forced"
    assert [(s["start"], s["end"]) for s in result["segments"]] == [(0.2, 0.8), (1.2, 1.8), (2.2, 2.8)]
    assert aligned_audio == [1, 2, 3]
    assert released == [True]


def test_auto_requires_aligner_instead_of_silent_vad_fallback(config):
    assert "required" in module.validate_llama_asr_config({**config, "timestamp_mode": "auto"})


@pytest.mark.parametrize("mode,parallel,text,expected", [
    ("vad", 2, "有文字", []),
    ("auto", 3, "有文字", []),
    ("qwen_forced", 2, "……！", []),
    ("auto", 2, "有文字", ["import", "join"]),
    ("qwen_forced", 2, "有文字", ["import", "join"]),
])
def test_imports_only_overlap_needed_alignment_with_remaining_work(
    monkeypatch, service, config, mode, parallel, text, expected,
):
    from app.services.recognition import alignment

    svc, audio, runtime, _ = service
    config.update(timestamp_mode=mode, parallel=parallel, aligner_model_path=str(audio.parent))
    mock_client(monkeypatch, texts={i: text for i in (1, 2, 3)})
    events, updates = [], []

    def join():
        assert runtime.stopped
        events.append("join")

    def start():
        assert not runtime.stopped
        assert updates[-1]["completed_chunks"] == 1
        events.append("import")
        return SimpleNamespace(result=join)

    def align(*args, **kwargs):
        assert events == expected
        return [{"text": text, "start": 0.1, "end": 0.9}]

    monkeypatch.setattr(module, "start_aligner_import", start)
    monkeypatch.setattr(alignment, "get_qwen_forced_aligner", lambda: SimpleNamespace(
        align=align, release=lambda: None))
    svc.transcribe(str(audio), runtime_config=config, progress_callback=updates.append)
    assert events == expected


def test_early_import_error_does_not_drop_required_alignment(monkeypatch, service, config):
    from app.services.recognition import alignment

    svc, audio, runtime, _ = service
    config.update(timestamp_mode="qwen_forced", aligner_model_path=str(audio.parent))
    mock_client(monkeypatch)
    released = []

    def failed():
        raise RuntimeError("missing aligner dependency")

    monkeypatch.setattr(module, "start_aligner_import", lambda: SimpleNamespace(result=failed))
    monkeypatch.setattr(alignment, "get_qwen_forced_aligner", lambda: SimpleNamespace(
        release=lambda: released.append(True)))
    with pytest.raises(RuntimeError, match="missing aligner dependency"):
        svc.transcribe(str(audio), runtime_config=config)
    assert runtime.stopped and released == [True]


def test_forced_alignment_skips_punctuation_only_segment(monkeypatch, service, config):
    from app.services.recognition import alignment

    svc, audio, _, _ = service
    mock_client(monkeypatch, texts={2: "。 …!?"})
    config.update(timestamp_mode="qwen_forced", aligner_model_path=str(audio.parent))
    aligned_texts = []

    def align(path, text, language, **kwargs):
        aligned_texts.append(text)
        return [{"text": text, "start": 0.2, "end": 0.8}]

    monkeypatch.setattr(alignment, "get_qwen_forced_aligner", lambda: SimpleNamespace(
        align=align, release=lambda: None))
    result = svc.transcribe(str(audio), runtime_config=config)

    assert aligned_texts == ["片段1。", "片段3。"]
    assert result["segments"] == [
        {"text": "片段1。", "start": 0.2, "end": 0.8},
        {"text": "片段3。", "start": 2.2, "end": 2.8},
    ]


def test_empty_alignment_fails_and_releases_model(monkeypatch, service, config):
    from app.services.recognition import alignment
    svc, audio, _, _ = service
    mock_client(monkeypatch)
    config.update(timestamp_mode="auto", aligner_model_path=str(audio.parent))
    released = []
    monkeypatch.setattr(alignment, "get_qwen_forced_aligner", lambda: SimpleNamespace(
        align=lambda *args, **kwargs: [], release=lambda: released.append(True)))
    with pytest.raises(RuntimeError, match="no timestamps"):
        svc.transcribe(str(audio), runtime_config=config)
    assert released == [True]


def test_mac_auto_asr_uses_metal_and_independent_alignment(monkeypatch, service, config, tmp_path):
    from app.services.recognition import alignment

    svc, audio, runtime, _ = service
    mock_client(monkeypatch)
    monkeypatch.setattr(
        module, "detect_host_capabilities",
        lambda: ComputeCapabilities(metal_available=True, mps_available=True),
    )
    alignment_devices = []

    def align(audio_path, text, language, **kwargs):
        alignment_devices.append(kwargs["device"])
        return [{"text": text, "start": 0.0, "end": 1.0}]

    aligner = SimpleNamespace(align=align, release=lambda: None)
    monkeypatch.setattr(alignment, "get_qwen_forced_aligner", lambda: aligner)
    config.update(device="auto", timestamp_mode="qwen_forced", aligner_model_path=str(tmp_path))
    result = svc.transcribe(str(audio), runtime_config=config)
    assert runtime.config["device"] == "metal"
    assert result["runtime_provider"] == "metal"
    assert result["timestamp_source"] == "qwen_forced"
    assert alignment_devices == ["auto", "auto", "auto"]
