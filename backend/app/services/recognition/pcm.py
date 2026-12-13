"""Decode mono 16 kHz PCM once and let long recordings page out between batches."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from app.core.paths import get_workspace_paths

# 10 minutes of mono float32 at 16 kHz occupy about 37 MiB.
_IN_MEMORY_SECONDS = 600


def load_mono_16k(path: Path):
    import numpy as np

    try:
        import soundfile as sf

        info = sf.info(str(path))
    except (ImportError, OSError, RuntimeError, ValueError):
        info = None
    if info and info.frames > 0:
        large = info.duration > _IN_MEMORY_SECONDS
        if not large and info.channels == 1 and info.samplerate == 16000:
            return sf.read(str(path), dtype="float32", always_2d=False)[0].reshape(-1)
    else:
        # Compressed inputs unsupported by libsndfile can expand many times over.
        large = path.is_file() and path.stat().st_size > 2 * 1024 * 1024
    cmd = [
        "ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe,crypto,data",
        "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1",
    ]

    def decode(output):
        completed = subprocess.run(
            cmd, stdout=output, stderr=subprocess.PIPE, timeout=1800,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if completed.returncode:
            reason = completed.stderr.decode("utf-8", errors="replace")[-500:]
            raise RuntimeError(f"FFmpeg could not decode audio: {reason}")
        return completed.stdout

    if not large:
        raw = decode(subprocess.PIPE)
        if not raw:
            raise RuntimeError("Audio contains no samples")
        return np.frombuffer(bytearray(raw), dtype="<f4")

    directory = get_workspace_paths().temporary("asr-pcm")
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile(dir=directory) as pcm:
        decode(pcm)
        if not pcm.seek(0, 2):
            raise RuntimeError("Audio contains no samples")
        # Copy-on-write gives torch a writable array without materializing the recording.
        return np.memmap(pcm, dtype="<f4", mode="c")
