"""Host accelerator discovery and component-specific device resolution."""

from __future__ import annotations

import importlib
import json
import os
import platform
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
from typing import Literal

Component = Literal["sherpa_onnx", "uvr", "llama_cpp", "moss_cpp", "torch", "transformers"]
_COMPONENT_BACKENDS: dict[Component, tuple[str, ...]] = {
    "sherpa_onnx": ("cuda",),
    "uvr": ("cuda", "mps"),
    "llama_cpp": ("cuda", "metal"),
    "moss_cpp": ("cuda", "metal"),
    "torch": ("cuda", "mps"),
    "transformers": ("cuda", "mps"),
}
_TORCH_COMPONENTS = {"torch", "transformers", "uvr"}


@dataclass(frozen=True)
class ComputeCapabilities:
    cuda_available: bool = False
    mps_available: bool = False
    metal_available: bool = False
    torch_cuda_available: bool = False
    sherpa_cuda_available: bool = False
    onnx_providers: tuple[str, ...] = ()
    cpu_count: int = 1
    memory_bytes: int = 0
    cuda_vram_bytes: int = 0
    # PyTorch and the ONNX providers used by UVR are verified together on demand.
    torch_checked: bool = True

    def gpu_backends(self, component: Component) -> tuple[str, ...]:
        availability = {
            "cuda": self.cuda_available,
            "mps": self.mps_available,
            "metal": self.metal_available,
        }
        if component in _TORCH_COMPONENTS:
            availability["cuda"] = self.torch_cuda_available
        if component == "sherpa_onnx":
            availability["cuda"] = self.cuda_available and self.sherpa_cuda_available
        if component == "uvr":
            availability["cuda"] &= "CUDAExecutionProvider" in self.onnx_providers
            availability["mps"] &= "CoreMLExecutionProvider" in self.onnx_providers
        return tuple(backend for backend in _COMPONENT_BACKENDS[component] if availability[backend])

    def as_dict(self) -> dict[str, object]:
        return {
            **asdict(self),
            "recommended_gpu_backend": (
                "cuda" if self.cuda_available else "metal" if self.metal_available
                else "mps" if self.mps_available else None
            ),
            "component_gpu_backends": {
                component: next(iter(self.gpu_backends(component)), None)
                for component in _COMPONENT_BACKENDS
                if self.torch_checked or component not in _TORCH_COMPONENTS
            },
        }


def resolve_compute_device(
    setting: str, component: Component, capabilities: ComputeCapabilities,
) -> str:
    """Resolve a validated setting against an immutable host snapshot."""
    available = capabilities.gpu_backends(component)
    if setting == "cpu":
        return "cpu"
    if setting in {"auto", "gpu"}:
        if available:
            return available[0]
        if setting == "auto":
            return "cpu"
    elif setting in available:
        return setting
    raise ValueError(
        f"{component}: requested device '{setting}' is unavailable. "
        f"Available devices: {', '.join(('cpu', *available))}. "
        "Select auto or cpu, or install the required GPU runtime/provider."
    )


_CAPABILITIES_CACHE_LOCK = threading.Lock()
_TORCH_PROBE_LOCK = threading.Lock()
_CAPABILITIES_CACHE_KEY: tuple[object, ...] | None = None
_CAPABILITIES_CACHE_VALUE: ComputeCapabilities | None = None
_DEFAULT_RESIDENCY_MIN_VRAM_BYTES = 16 * 1024**3


def clear_compute_capabilities_cache() -> None:
    global _CAPABILITIES_CACHE_KEY, _CAPABILITIES_CACHE_VALUE
    with _TORCH_PROBE_LOCK, _CAPABILITIES_CACHE_LOCK:
        _CAPABILITIES_CACHE_KEY = None
        _CAPABILITIES_CACHE_VALUE = None


def supports_model_residency(
    capabilities: ComputeCapabilities | None = None,
    *,
    min_vram_bytes: int = _DEFAULT_RESIDENCY_MIN_VRAM_BYTES,
    probe: bool = True,
) -> bool:
    """Check whether GPU memory is sufficient to keep local models resident."""
    if capabilities is not None:
        caps = capabilities
    elif not probe:
        # The queue can read the immutable snapshot without waiting for a cold probe.
        caps = _CAPABILITIES_CACHE_VALUE
        if caps is None:
            return False
    else:
        caps = detect_host_capabilities()
    return bool(caps.cuda_available and caps.cuda_vram_bytes >= min_vram_bytes)


def _capabilities_probe_signature() -> tuple[object, ...]:
    return (
        id(importlib),
        id(sys),
        getattr(sys, "platform", ""),
        id(platform),
        id(subprocess.run),
    )


def detect_host_capabilities() -> ComputeCapabilities:
    """Report hardware and native runtimes without loading PyTorch or ONNX Runtime."""
    global _CAPABILITIES_CACHE_KEY, _CAPABILITIES_CACHE_VALUE
    signature = _capabilities_probe_signature()
    with _CAPABILITIES_CACHE_LOCK:
        if _CAPABILITIES_CACHE_VALUE is None or _CAPABILITIES_CACHE_KEY != signature:
            _CAPABILITIES_CACHE_VALUE = _probe_host_capabilities()
            _CAPABILITIES_CACHE_KEY = signature
        return _CAPABILITIES_CACHE_VALUE


def detect_compute_capabilities() -> ComputeCapabilities:
    """Verify devices once for tasks that need Torch, keeping host reports responsive."""
    global _CAPABILITIES_CACHE_VALUE
    with _TORCH_PROBE_LOCK:
        host = detect_host_capabilities()
        if host.torch_checked:
            return host
        if sys.platform == "win32":
            # Windows isolates ONNX in a subprocess to avoid DLL conflicts with Sherpa.
            with ThreadPoolExecutor(max_workers=1) as worker:
                pending = worker.submit(_onnx_providers)
                cuda, mps, vram = _torch_devices()
                providers = pending.result()
        else:
            cuda, mps, vram = _torch_devices()
            providers = _onnx_providers()
        verified = replace(
            host,
            torch_checked=True,
            torch_cuda_available=cuda,
            mps_available=mps,
            cuda_available=cuda or host.cuda_available,
            cuda_vram_bytes=vram or host.cuda_vram_bytes,
            onnx_providers=providers,
        )
        with _CAPABILITIES_CACHE_LOCK:
            _CAPABILITIES_CACHE_VALUE = verified
        return verified


def _onnx_providers() -> tuple[str, ...]:
    try:
        if sys.platform == "win32":
            probe = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    "import json, onnxruntime; "
                    "print(json.dumps(onnxruntime.get_available_providers()))",
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return tuple(json.loads(probe.stdout)) if probe.returncode == 0 else ()
        return tuple(importlib.import_module("onnxruntime").get_available_providers())
    except (ImportError, OSError, RuntimeError, subprocess.TimeoutExpired, ValueError):
        return ()


def _torch_devices() -> tuple[bool, bool, int]:
    torch_cuda = mps = False
    cuda_vram_bytes = 0
    try:
        torch = importlib.import_module("torch")
        torch_cuda = bool(torch.cuda.is_available())
        if torch_cuda:
            try:
                cuda_vram_bytes = int(torch.cuda.get_device_properties(0).total_memory)
            except (AttributeError, RuntimeError, OSError, TypeError, ValueError):
                cuda_vram_bytes = 0
        mps_backend = getattr(getattr(torch, "backends", None), "mps", None)
        mps = bool(mps_backend and mps_backend.is_available())
    except (ImportError, OSError, RuntimeError):
        pass
    return torch_cuda, mps, cuda_vram_bytes


def _cuda_driver_device() -> tuple[bool, int]:
    """Compute-only containers can expose the CUDA driver without nvidia-smi."""
    import ctypes

    try:
        if sys.platform == "win32":
            driver = ctypes.WinDLL("nvcuda.dll", winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
        elif sys.platform.startswith("linux"):
            driver = ctypes.CDLL("libcuda.so.1")
        else:
            return False, 0
        device = ctypes.c_int()
        if driver.cuInit(0) or driver.cuDeviceGet(ctypes.byref(device), 0):
            return False, 0
        total = ctypes.c_size_t()
        if driver.cuDeviceTotalMem_v2(ctypes.byref(total), device):
            return True, 0
        return True, total.value
    except (OSError, AttributeError):
        return False, 0


def _nvidia_device() -> tuple[bool, int]:
    """Query the first GPU and its memory in a single process."""
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=index,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return _cuda_driver_device()
    lines = (result.stdout or "").strip().splitlines()
    if result.returncode or not lines:
        return _cuda_driver_device()
    index, _, total = lines[0].partition(",")
    if not index.strip().isdigit():
        return False, 0
    total = total.strip()
    return True, int(total) * 1024**2 if total.isdigit() else 0


def _probe_host_capabilities() -> ComputeCapabilities:
    cuda, cuda_vram_bytes = _nvidia_device()
    sherpa_cuda = False
    try:
        sherpa_cuda = "+cuda" in str(importlib.import_module("sherpa_onnx").__version__).lower()
    except (ImportError, OSError):
        pass
    memory = 0
    try:
        memory = int(importlib.import_module("psutil").virtual_memory().total)
    except (ImportError, OSError):
        pass
    return ComputeCapabilities(
        torch_checked=False,
        cuda_available=cuda,
        metal_available=(
            platform.system() == "Darwin" and platform.machine().lower() in {"arm64", "aarch64"}
        ),
        sherpa_cuda_available=sherpa_cuda,
        cpu_count=os.cpu_count() or 1,
        memory_bytes=memory,
        cuda_vram_bytes=cuda_vram_bytes,
    )
