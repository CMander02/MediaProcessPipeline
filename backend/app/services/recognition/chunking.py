"""Shared ASR audio chunking helpers."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import math
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AudioChunk:
    start: float
    end: float

    def as_dict(self) -> dict[str, float]:
        return {"start": self.start, "end": self.end}


class ASRChunker:
    """Chunk audio for ASR providers using Silero VAD or fixed ffmpeg slices."""

    def __init__(self, *, silero_onnx_model_path: str = "") -> None:
        self.silero_onnx_model_path = silero_onnx_model_path
        self._torch_vad_model = None
        self._torch_vad_utils = None

    def chunks(
        self,
        audio_path: str | Path,
        *,
        strategy: str,
        max_duration: float = 30.0,
        allow_fallback: bool = True,
    ) -> list[AudioChunk]:
        audio = Path(audio_path)
        normalized = self._normalize_strategy(strategy)
        try:
            if normalized == "silero_onnx":
                return self._silero_onnx_chunks(audio, max_duration)
            if normalized == "silero_torch":
                return self._silero_torch_chunks(audio, max_duration)
            return self.fixed_chunks(audio, max_duration)
        except Exception:
            if not allow_fallback:
                raise
            logger.warning(
                "ASR chunking strategy %s failed; falling back to ffmpeg fixed chunks",
                normalized,
                exc_info=True,
            )
            return self.fixed_chunks(audio, max_duration)

    def fixed_chunks(self, audio_path: str | Path, max_duration: float) -> list[AudioChunk]:
        duration = self.probe_duration(audio_path)
        if duration <= 0:
            return [AudioChunk(0.0, round(max_duration, 3))]

        # The export API addresses milliseconds. Round the final sample up so
        # a clip just over a boundary never loses its tail or sends an empty WAV.
        total_ms = math.ceil(round(duration * 1000, 6))
        step_ms = max(1, int(max_duration * 1000))
        return [
            AudioChunk(start / 1000, min(start + step_ms, total_ms) / 1000)
            for start in range(0, total_ms, step_ms)
        ]

    def sherpa_vad_chunks(
        self,
        audio_path: str | Path,
        *,
        model_path: str | Path,
        max_duration: float = 30.0,
        min_silence_duration: float = 0.4,
        samples: Any = None,
    ) -> list[AudioChunk]:
        """Stream decoded PCM through sherpa VAD with bounded memory usage."""
        import numpy as np

        try:
            import sherpa_onnx
        except ImportError as exc:
            raise RuntimeError("sherpa-onnx is required for VAD chunking") from exc

        vad_model = Path(model_path).expanduser().resolve()
        if not vad_model.is_file():
            raise FileNotFoundError(f"Sherpa VAD model not found: {vad_model}")

        sample_rate = 16000
        config = sherpa_onnx.VadModelConfig()
        config.silero_vad.model = str(vad_model)
        config.silero_vad.threshold = 0.5
        config.silero_vad.min_silence_duration = min_silence_duration
        config.silero_vad.min_speech_duration = 0.2
        config.silero_vad.max_speech_duration = max_duration
        config.sample_rate = sample_rate
        config.num_threads = 1
        config.provider = "cpu"
        if not config.validate():
            raise RuntimeError(f"Invalid sherpa VAD configuration for {vad_model}")

        window_size = int(config.silero_vad.window_size)
        vad = sherpa_onnx.VoiceActivityDetector(
            config,
            buffer_size_in_seconds=max(60.0, max_duration * 3.0),
        )
        if samples is not None:
            # Callers that already decoded 16 kHz mono audio can reuse it for VAD.
            chunks: list[AudioChunk] = []
            def collect() -> None:
                while not vad.empty():
                    segment = vad.front
                    start = float(segment.start) / sample_rate
                    end = min(start + len(segment.samples) / sample_rate, len(samples) / sample_rate)
                    if end > start:
                        chunks.append(AudioChunk(round(start, 3), round(end, 3)))
                    vad.pop()
            for offset in range(0, len(samples), window_size):
                frame = samples[offset : offset + window_size]
                if len(frame) < window_size:
                    frame = np.pad(frame, (0, window_size - len(frame)))
                vad.accept_waveform(frame)
                collect()
            vad.flush()
            collect()
            if not chunks:
                chunks = [AudioChunk(0.0, len(samples) / sample_rate)]
            return self._merge_vad_chunks(chunks, max_duration)
        command = [
            "ffmpeg",
            "-protocol_whitelist", "file,pipe,crypto,data",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(Path(audio_path)),
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "-f",
            "f32le",
            "pipe:1",
        ]
        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            raise RuntimeError("ffmpeg not found in PATH; install FFmpeg for ASR chunking") from exc

        chunks: list[AudioChunk] = []
        remainder = np.empty(0, dtype=np.float32)

        def drain() -> None:
            while not vad.empty():
                segment = vad.front
                start = float(segment.start) / sample_rate
                end = start + len(segment.samples) / sample_rate
                chunks.append(AudioChunk(round(start, 3), round(end, 3)))
                vad.pop()

        assert process.stdout is not None
        try:
            while True:
                raw = process.stdout.read(window_size * 4 * 64)
                if not raw:
                    break
                samples = np.frombuffer(raw, dtype=np.float32).copy()
                remainder = np.concatenate((remainder, samples))
                offset = 0
                while len(remainder) - offset >= window_size:
                    vad.accept_waveform(remainder[offset : offset + window_size])
                    offset += window_size
                    drain()
                remainder = remainder[offset:]
            if len(remainder):
                padded = np.zeros(window_size, dtype=np.float32)
                padded[: len(remainder)] = remainder
                vad.accept_waveform(padded)
            vad.flush()
            drain()
            stderr = process.stderr.read() if process.stderr is not None else b""
            return_code = process.wait()
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()

        if return_code != 0:
            message = stderr.decode(errors="replace")[:500]
            raise RuntimeError(f"ffmpeg failed while streaming audio to sherpa VAD: {message}")
        if not chunks:
            return self.fixed_chunks(audio_path, max_duration)
        return self._merge_vad_chunks(chunks, max_duration)

    @staticmethod
    def _merge_vad_chunks(chunks: list[AudioChunk], max_duration: float) -> list[AudioChunk]:
        merged: list[AudioChunk] = []
        for chunk in chunks:
            if not merged:
                merged.append(chunk)
                continue
            previous = merged[-1]
            combined_duration = chunk.end - previous.start
            if chunk.start - previous.end <= 0.5 and combined_duration <= max_duration:
                merged[-1] = AudioChunk(previous.start, chunk.end)
            else:
                merged.append(chunk)
        result: list[AudioChunk] = []
        for chunk in merged:
            result.extend(ASRChunker._split_evenly(chunk, max_duration))
        return result

    def export_wav(self, audio_path: str | Path, chunk: AudioChunk, wav_path: str | Path) -> None:
        # A prepared ASR WAV can be sliced at sample boundaries without
        # starting an ffmpeg process or decoding the same file for every part.
        if Path(audio_path).suffix.lower() == ".wav":
            try:
                with wave.open(str(audio_path), "rb") as src:
                    if (src.getnchannels(), src.getsampwidth(), src.getframerate()) == (
                        1,
                        2,
                        16000,
                    ):
                        start, end = round(chunk.start * 16000), round(chunk.end * 16000)
                        src.setpos(start)
                        frames = src.readframes(max(0, end - start))
                        if not frames:
                            raise ValueError("音频分段没有有效采样")
                        with wave.open(str(wav_path), "wb") as dest:
                            dest.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                            dest.writeframes(frames)
                        return
            except (wave.Error, EOFError):
                pass  # ffmpeg also supports compressed and extensible WAV variants.
        duration = max(0.0, chunk.end - chunk.start)
        cmd = [
            "ffmpeg",
            "-protocol_whitelist", "file,pipe,crypto,data",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{chunk.start:.3f}",
            "-t",
            f"{duration:.3f}",
            "-i",
            str(audio_path),
            "-ac",
            "1",
            "-ar",
            "16000",
            str(wav_path),
        ]
        try:
            subprocess.run(cmd, check=True, capture_output=True, timeout=180)
        except FileNotFoundError as e:
            raise RuntimeError("ffmpeg not found in PATH; install FFmpeg for ASR chunking") from e
        except subprocess.CalledProcessError as e:
            stderr = e.stderr.decode(errors="replace") if e.stderr else ""
            raise RuntimeError(f"ffmpeg failed to export ASR chunk: {stderr[:500]}") from e

    def probe_duration(self, audio_path: str | Path) -> float:
        cmd = [
            "ffprobe",
            "-protocol_whitelist", "file,pipe,crypto,data",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ]
        try:
            result = subprocess.run(cmd, check=True, capture_output=True, timeout=30, text=True, encoding="utf-8", errors="replace")
            return float(result.stdout.strip())
        except FileNotFoundError as e:
            raise RuntimeError("ffprobe not found in PATH; install FFmpeg for ASR chunking") from e
        except (subprocess.CalledProcessError, ValueError) as e:
            raise RuntimeError(f"Failed to probe audio duration: {audio_path}") from e

    @staticmethod
    def _normalize_strategy(strategy: str | None) -> str:
        normalized = (strategy or "ffmpeg").strip().lower()
        aliases = {
            "vad": "silero_torch",
            "torch": "silero_torch",
            "silero": "silero_torch",
            "onnx": "silero_onnx",
            "auto": "silero_onnx",
            "fixed": "ffmpeg",
        }
        return aliases.get(normalized, normalized)

    def _silero_torch_chunks(self, audio_path: Path, max_duration: float) -> list[AudioChunk]:
        import torch
        import torchaudio

        if self._torch_vad_model is None:
            torch.serialization.add_safe_globals([torch.torch_version.TorchVersion])
            model, utils = torch.hub.load("snakers4/silero-vad", "silero_vad", trust_repo=True)
            self._torch_vad_model = model
            self._torch_vad_utils = utils

        waveform, sample_rate = torchaudio.load(str(audio_path))
        if waveform.shape[0] > 1:
            waveform = waveform.mean(dim=0, keepdim=True)
        if sample_rate != 16000:
            waveform = torchaudio.functional.resample(waveform, sample_rate, 16000)
            sample_rate = 16000

        get_ts = self._torch_vad_utils[0]
        timestamps = get_ts(
            waveform.squeeze(),
            self._torch_vad_model,
            sampling_rate=sample_rate,
            return_seconds=True,
        )
        if not timestamps:
            duration = waveform.shape[1] / sample_rate
            return [AudioChunk(0.0, round(float(duration), 3))]

        raw: list[AudioChunk] = []
        for ts in timestamps:
            start = ts.get("start", ts.get("start_sec", 0))
            end = ts.get("end", ts.get("end_sec", 0))
            if isinstance(start, int) and start > 1000:
                start = start / sample_rate
                end = end / sample_rate
            raw.append(AudioChunk(float(start), float(end)))
        return self._merge_and_split(raw, max_duration)

    def _silero_onnx_chunks(self, audio_path: Path, max_duration: float) -> list[AudioChunk]:
        model_path = Path(self.silero_onnx_model_path).expanduser()
        if not self.silero_onnx_model_path or not model_path.exists():
            raise FileNotFoundError(
                "Silero ONNX model path is empty or missing; configure silero_onnx_model_path"
            )

        import numpy as np
        import onnxruntime as ort

        waveform = self._load_audio_float32(audio_path)
        if waveform.size == 0:
            return self.fixed_chunks(audio_path, max_duration)

        session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
        input_names = [item.name for item in session.get_inputs()]
        output_names = [item.name for item in session.get_outputs()]
        logger.info(
            "Silero ONNX initialized: model=%s providers=%s inputs=%s outputs=%s",
            model_path,
            session.get_providers(),
            input_names,
            output_names,
        )
        input_name = "input" if "input" in input_names else input_names[0]
        state_name = "state" if "state" in input_names else None
        sr_name = "sr" if "sr" in input_names else None

        sample_rate = 16000
        window = 512
        threshold = 0.5
        neg_threshold = 0.35
        min_silence = int(0.5 * sample_rate)
        speech_pad = int(0.1 * sample_rate)
        state = np.zeros((2, 1, 128), dtype=np.float32)

        raw: list[AudioChunk] = []
        triggered = False
        speech_start = 0
        silence_start: int | None = None

        for offset in range(0, waveform.size, window):
            frame = waveform[offset:offset + window]
            if frame.size < window:
                frame = np.pad(frame, (0, window - frame.size))
            feed: dict[str, Any] = {input_name: frame.reshape(1, -1).astype(np.float32)}
            if state_name:
                feed[state_name] = state
            if sr_name:
                feed[sr_name] = np.array(sample_rate, dtype=np.int64)

            outputs = session.run(output_names or None, feed)
            prob = float(np.ravel(outputs[0])[0])
            if state_name and len(outputs) > 1:
                candidate = outputs[1]
                if getattr(candidate, "shape", None) == state.shape:
                    state = candidate

            if prob >= threshold and not triggered:
                triggered = True
                speech_start = max(0, offset - speech_pad)
                silence_start = None
            elif prob < neg_threshold and triggered:
                if silence_start is None:
                    silence_start = offset
                if offset - silence_start >= min_silence:
                    raw.append(
                        AudioChunk(
                            round(speech_start / sample_rate, 3),
                            round(min(waveform.size, silence_start + speech_pad) / sample_rate, 3),
                        )
                    )
                    triggered = False
                    silence_start = None
            elif prob >= threshold:
                silence_start = None

        if triggered:
            raw.append(
                AudioChunk(
                    round(speech_start / sample_rate, 3),
                    round(waveform.size / sample_rate, 3),
                )
            )
        if not raw:
            return self.fixed_chunks(audio_path, max_duration)
        return self._merge_and_split(raw, max_duration)

    @staticmethod
    def _merge_and_split(raw_segments: list[AudioChunk], max_duration: float) -> list[AudioChunk]:
        merge_gap = 0.3
        merged: list[AudioChunk] = []
        for segment in raw_segments:
            if merged and (segment.start - merged[-1].end) < merge_gap:
                merged[-1] = AudioChunk(merged[-1].start, segment.end)
            else:
                merged.append(AudioChunk(segment.start, segment.end))

        final: list[AudioChunk] = []
        for chunk in merged:
            duration = chunk.end - chunk.start
            if duration <= max_duration:
                final.append(AudioChunk(round(chunk.start, 3), round(chunk.end, 3)))
                continue

            internal = [
                segment for segment in raw_segments
                if segment.start >= chunk.start and segment.end <= chunk.end
            ]
            if len(internal) < 2:
                final.extend(ASRChunker._split_evenly(chunk, max_duration))
                continue

            current = chunk.start
            while chunk.end - current > max_duration:
                target = current + max_duration
                gap = min(
                    (
                        (internal[i].end + internal[i + 1].start) / 2
                        for i in range(len(internal) - 1)
                        if current < (internal[i].end + internal[i + 1].start) / 2 <= target
                    ),
                    key=lambda value: abs(value - target),
                    default=target,
                )
                final.append(AudioChunk(round(current, 3), round(gap, 3)))
                current = gap
            if chunk.end - current >= 0.1:
                final.append(AudioChunk(round(current, 3), round(chunk.end, 3)))

        return final

    @staticmethod
    def _split_evenly(chunk: AudioChunk, max_duration: float) -> list[AudioChunk]:
        duration = chunk.end - chunk.start
        if duration <= max_duration:
            return [chunk]
        n_slices = int(-(-duration // max_duration))
        slice_duration = duration / n_slices
        pieces: list[AudioChunk] = []
        for index in range(n_slices):
            start = chunk.start + index * slice_duration
            end = chunk.start + (index + 1) * slice_duration if index < n_slices - 1 else chunk.end
            pieces.append(AudioChunk(round(start, 3), round(end, 3)))
        return pieces

    @staticmethod
    def _load_audio_float32(audio_path: Path) -> Any:
        import numpy as np

        with tempfile.NamedTemporaryFile(suffix=".f32", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        cmd = [
            "ffmpeg",
            "-protocol_whitelist", "file,pipe,crypto,data",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(audio_path),
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "f32le",
            str(tmp_path),
        ]
        try:
            subprocess.run(cmd, check=True, capture_output=True)
            return np.fromfile(tmp_path, dtype=np.float32)
        except FileNotFoundError as e:
            raise RuntimeError("ffmpeg not found in PATH; install FFmpeg for ASR chunking") from e
        except subprocess.CalledProcessError as e:
            stderr = e.stderr.decode(errors="replace") if e.stderr else ""
            raise RuntimeError(f"ffmpeg failed to prepare audio for Silero ONNX: {stderr[:500]}") from e
        finally:
            tmp_path.unlink(missing_ok=True)
