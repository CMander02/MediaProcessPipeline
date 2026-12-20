"""Starting, polling and running native engines must not import PyTorch."""

from __future__ import annotations

import asyncio
import ctypes
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.api.routes import auth  # noqa: E402
from app.core import compute_device as devices  # noqa: E402
from app.core import remote_execution, settings  # noqa: E402
from app.services.recognition import sherpa_runtime  # noqa: E402


def test_daemon_import_and_idle_cleanup_leave_torch_unloaded(tmp_path):
    # Other tests may already have imported Torch in pytest's interpreter.
    probe = """
import sys
from app.core import settings
settings._runtime_settings = settings.RuntimeSettings(data_root=sys.argv[1])
import app.main
from app.core import compute_device, remote_execution
from app.core.pipeline_steps.transcription import _release_uvr_gpu_resources
from app.services.recognition.alignment import get_qwen_forced_aligner

compute_device._nvidia_device = lambda: (False, 0)
assert not remote_execution.host_capabilities()["torch_checked"]
_release_uvr_gpu_resources()
aligner = get_qwen_forced_aligner()
assert aligner.align_batch(["unused"], [" "], "zh", model_path="unused") == [[]]
aligner.release()
assert not {"torch", "transformers", "qwen_asr", "nagisa"}.intersection(sys.modules)
"""
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", probe, str(tmp_path)],
        cwd=Path(__file__).resolve().parents[1] / "backend",
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert result.returncode == 0, result.stderr


@pytest.fixture
def host(monkeypatch, tmp_path):
    devices.clear_compute_capabilities_cache()
    monkeypatch.setattr(
        settings, "_runtime_settings", settings.RuntimeSettings(data_root=str(tmp_path))
    )
    calls = []

    def load(name):
        calls.append(name)
        if name == "sherpa_onnx":
            return SimpleNamespace(__version__="1.0+cuda")
        if name == "psutil":
            return SimpleNamespace(virtual_memory=lambda: SimpleNamespace(total=8 * 1024**3))
        raise AssertionError(f"Unexpected runtime import: {name}")

    def smi(command, **kwargs):
        assert command[0] == "nvidia-smi"
        calls.append(command[1])
        return SimpleNamespace(returncode=0, stdout="0, 24576\n1, 8192")

    def providers():
        calls.append("onnx")
        return ("CUDAExecutionProvider",)

    monkeypatch.setattr(devices, "importlib", SimpleNamespace(import_module=load))
    monkeypatch.setattr(devices, "subprocess", SimpleNamespace(run=smi))
    monkeypatch.setattr(devices, "_onnx_providers", providers)
    yield calls
    devices.clear_compute_capabilities_cache()


@pytest.mark.asyncio
async def test_access_and_polls_use_native_devices_then_publish_torch_support(host, monkeypatch):
    from app.services.analysis.local_llm_runtime import LocalLlamaCppRuntime

    app = FastAPI()
    app.include_router(auth.router, prefix="/api")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
        response, worker = await asyncio.gather(
            client.get("/api/capabilities"), asyncio.to_thread(remote_execution.host_capabilities)
        )
        initial = response.json()["compute_capabilities"]
        assert initial["torch_checked"] is worker["torch_checked"] is False
        assert initial["component_gpu_backends"] == {
            "llama_cpp": "cuda",
            "moss_cpp": "cuda",
            "sherpa_onnx": "cuda",
        }
        assert worker["component_gpu_backends"] == initial["component_gpu_backends"]
        assert LocalLlamaCppRuntime._resolve_device("auto") == "cuda"
        assert sherpa_runtime.SherpaRuntime._provider_candidates("auto") == ("cuda", "cpu")
        assert host.count("sherpa_onnx") == 1
        assert "onnx" not in host
        assert devices.supports_model_residency()
        assert devices.supports_model_residency(probe=False)
        native_calls = list(host)

        started, release = threading.Event(), threading.Event()

        def torch_devices():
            host.append("torch")
            started.set()
            assert release.wait(timeout=10)
            return True, False, 24 * 1024**3

        monkeypatch.setattr(devices, "_torch_devices", torch_devices)
        task = asyncio.create_task(asyncio.to_thread(devices.detect_compute_capabilities))
        try:
            assert await asyncio.to_thread(started.wait, 5)
            # A slow first import must not stall a later health or capability request.
            pending = await asyncio.wait_for(client.get("/api/capabilities"), timeout=3)
            assert pending.json()["compute_capabilities"] == initial
            assert remote_execution.host_capabilities() == worker
        finally:
            release.set()
            verified = await task
        assert devices.resolve_compute_device("auto", "torch", verified) == "cuda"
        assert devices.detect_compute_capabilities() is verified
        upgraded = (await client.get("/api/capabilities")).json()["compute_capabilities"]
        assert upgraded["torch_checked"] and upgraded["torch_cuda_available"]
        assert upgraded["component_gpu_backends"]["uvr"] == "cuda"
        assert remote_execution.host_capabilities() == verified.as_dict()
        assert host[: len(native_calls)] == native_calls
        assert sorted(host[len(native_calls) :]) == ["onnx", "torch"]


def test_cpu_only_torch_does_not_discard_native_cuda(host, monkeypatch):
    devices.detect_host_capabilities()
    monkeypatch.setattr(devices, "_torch_devices", lambda: (False, False, 0))
    verified = devices.detect_compute_capabilities()
    assert verified.torch_checked
    assert devices.resolve_compute_device("auto", "torch", verified) == "cpu"
    assert devices.resolve_compute_device("auto", "llama_cpp", verified) == "cuda"
    with pytest.raises(ValueError, match="unavailable"):
        devices.resolve_compute_device("gpu", "transformers", verified)


def test_metal_is_reported_before_mps_is_verified(host, monkeypatch):
    monkeypatch.setattr(devices, "_nvidia_device", lambda: (False, 0))
    monkeypatch.setattr(
        devices, "platform", SimpleNamespace(system=lambda: "Darwin", machine=lambda: "arm64")
    )
    initial = devices.detect_host_capabilities()
    assert devices.resolve_compute_device("auto", "llama_cpp", initial) == "metal"
    assert "torch" not in initial.as_dict()["component_gpu_backends"]
    monkeypatch.setattr(devices, "_torch_devices", lambda: (False, True, 0))
    monkeypatch.setattr(devices, "_onnx_providers", lambda: ("CoreMLExecutionProvider",))
    verified = devices.detect_compute_capabilities()
    assert devices.resolve_compute_device("auto", "uvr", verified) == "mps"
    assert devices.resolve_compute_device("gpu", "torch", verified) == "mps"
    assert devices.resolve_compute_device("gpu", "llama_cpp", verified) == "metal"


@pytest.mark.parametrize("present", [False, True])
def test_linux_cuda_driver_can_be_visible_without_nvidia_smi(monkeypatch, present):
    def missing(*args, **kwargs):
        raise FileNotFoundError("nvidia-smi")

    def total_memory(pointer, device):
        assert device.value == 0
        ctypes.cast(pointer, ctypes.POINTER(ctypes.c_size_t))[0] = 24 * 1024**3
        return 0

    driver = SimpleNamespace(
        cuInit=lambda _: 0,
        cuDeviceGet=lambda pointer, index: 0 if present else 1,
        cuDeviceTotalMem_v2=total_memory,
    )
    monkeypatch.setattr(devices, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(
        devices,
        "subprocess",
        SimpleNamespace(run=missing, TimeoutExpired=subprocess.TimeoutExpired),
    )
    monkeypatch.setattr(ctypes, "CDLL", lambda name: driver)
    assert devices._nvidia_device() == (present, 24 * 1024**3 if present else 0)


def test_sherpa_finds_windows_cuda_dlls_without_importing_torch(tmp_path, monkeypatch):
    lib = tmp_path / "torch" / "lib"
    lib.mkdir(parents=True)
    paths = []
    monkeypatch.setattr(sherpa_runtime, "_dll_directory_handles", [])
    monkeypatch.setattr(
        sherpa_runtime, "os", SimpleNamespace(name="nt", add_dll_directory=paths.append)
    )
    spec = SimpleNamespace(origin=str(lib.parent / "__init__.py"))
    monkeypatch.setattr(
        sherpa_runtime, "importlib", SimpleNamespace(util=SimpleNamespace(find_spec=lambda _: spec))
    )
    monkeypatch.setitem(sys.modules, "torch", None)
    sherpa_runtime._prepare_windows_cuda_dlls()
    sherpa_runtime._prepare_windows_cuda_dlls()
    assert paths == [str(lib)]


@pytest.mark.asyncio
async def test_first_transformers_probe_runs_outside_event_loop(monkeypatch):
    from app.services.analysis import llm

    thread_ids = []
    monkeypatch.setattr(
        llm, "get_runtime_settings", lambda: SimpleNamespace(local_llm_model_path="test")
    )

    def probe():
        thread_ids.append(threading.get_ident())
        raise RuntimeError("stop before loading model")

    monkeypatch.setattr(llm, "detect_compute_capabilities", probe)
    with pytest.raises(RuntimeError, match="stop before loading model"):
        await llm.LLMService()._call_local("test")
    assert len(thread_ids) == 1 and thread_ids[0] != threading.get_ident()


@pytest.mark.asyncio
async def test_windows_uvr_selects_isolated_cuda_worker_off_loop(monkeypatch):
    from app.services.preprocessing import uvr

    main = threading.get_ident()

    def probe():
        assert threading.get_ident() != main
        return devices.ComputeCapabilities(cuda_available=True, torch_cuda_available=True)

    monkeypatch.setattr(uvr, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(uvr, "get_runtime_settings", lambda: SimpleNamespace(uvr_device="auto"))
    monkeypatch.setattr(uvr, "detect_compute_capabilities", probe)
    monkeypatch.setattr(uvr, "_separate_vocals_in_subprocess", lambda *args: {"worker": "cuda"})
    assert await uvr.separate_vocals("test.wav") == {"worker": "cuda"}
