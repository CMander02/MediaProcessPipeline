"""Qwen3 ForcedAligner post-processing for local ASR transcripts."""

from __future__ import annotations

import gc
import logging
import sys
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from threading import RLock
from typing import Any

from app.core.compute_device import detect_compute_capabilities, resolve_compute_device

logger = logging.getLogger(__name__)

_LANGUAGE_NAMES = {
    "zh": "Chinese",
    "chinese": "Chinese",
    "en": "English",
    "english": "English",
    "yue": "Cantonese",
    "cantonese": "Cantonese",
    "ja": "Japanese",
    "jp": "Japanese",
    "japanese": "Japanese",
    "ko": "Korean",
    "korean": "Korean",
    "de": "German",
    "german": "German",
    "fr": "French",
    "french": "French",
    "es": "Spanish",
    "spanish": "Spanish",
    "it": "Italian",
    "italian": "Italian",
    "pt": "Portuguese",
    "portuguese": "Portuguese",
    "ru": "Russian",
    "russian": "Russian",
}


def _import_aligner() -> tuple[Any, Any]:
    try:
        import torch

        from app.services.recognition.qwen_imports import import_forced_aligner
        from app.services.transformers_imports import parallel_transformers_imports

        with parallel_transformers_imports(aligner=True):
            Qwen3ForcedAligner = import_forced_aligner()
    except ImportError as exc:
        raise RuntimeError("qwen-asr is required when asr_timestamp_mode is qwen_forced") from exc
    return torch, Qwen3ForcedAligner


def start_aligner_import() -> Future[tuple[Any, Any]] | None:
    """Import Python modules during a long transcription. Leave weights and CUDA to _get."""
    if sys.platform != "win32" or "qwen_asr" in sys.modules:
        return None
    worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="qwen-import")
    try:
        return worker.submit(_import_aligner)
    finally:
        # Let the one job finish, without delaying ASR cancellation or retaining an idle worker.
        worker.shutdown(wait=False)


class QwenForcedAlignerRuntime:
    def __init__(self) -> None:
        self._lock = RLock()
        self._aligner: Any | None = None
        self._key: tuple[str, str] | None = None
        self._requested_key: tuple[str, str] | None = None

    @staticmethod
    def _normalize_language_name(language: str) -> str:
        language_name = _LANGUAGE_NAMES.get(language.strip().lower(), language.strip())
        if not language_name or language_name.lower() in {"auto", "unknown"}:
            return "Chinese"
        return language_name

    @staticmethod
    def _normalize_audio_arg(audio: str | Path | tuple[Any, int]) -> str | tuple[Any, int]:
        if isinstance(audio, tuple):
            return audio
        return str(Path(audio).resolve())

    def align(
        self,
        audio_path: str | Path | tuple[Any, int],
        text: str,
        language: str,
        *,
        model_path: str | Path,
        device: str = "auto",
    ) -> list[dict[str, Any]]:
        if not text.strip():
            return []
        aligner = self._get(model_path, device)
        language_name = self._normalize_language_name(language)
        results = aligner.align(
            audio=self._normalize_audio_arg(audio_path),
            text=text,
            language=language_name,
        )
        if not results:
            return []
        units = [
            {
                "text": str(item.text),
                "start": float(item.start_time),
                "end": float(item.end_time),
            }
            for item in results[0]
        ]
        return _restore_source_text(units, text)

    def align_batch(
        self,
        audios: list[str | Path | tuple[Any, int]],
        texts: list[str],
        language: str | list[str],
        *,
        model_path: str | Path,
        device: str = "auto",
        batch_size: int = 16,
        progress_callback: Any | None = None,
    ) -> list[list[dict[str, Any]]]:
        """Run forced alignment in GPU/CPU batches using in-memory waveforms or paths."""
        if not audios:
            return []
        if len(audios) != len(texts):
            raise ValueError(f"align_batch length mismatch: audios={len(audios)}, texts={len(texts)}")
        if isinstance(language, str):
            lang_names = [self._normalize_language_name(language)] * len(texts)
        else:
            if len(language) != len(texts):
                raise ValueError("align_batch language list length must match texts")
            lang_names = [self._normalize_language_name(item) for item in language]

        outputs: list[list[dict[str, Any]]] = [[] for _ in texts]
        active_indices = [idx for idx, text in enumerate(texts) if text.strip()]
        if not active_indices:
            return outputs
        aligner = self._get(model_path, device)
        normalized_device = self._key[1] if self._key else "cpu"
        effective_batch = max(1, min(32, int(batch_size)))
        if not normalized_device.startswith("cuda"):
            effective_batch = min(effective_batch, 4)
        total = len(active_indices)
        completed = 0

        def _convert_results(raw_results: list[Any], batch_texts: list[str]) -> list[list[dict[str, Any]]]:
            parsed_batch: list[list[dict[str, Any]]] = []
            for raw, source_text in zip(raw_results, batch_texts):
                units = [
                    {
                        "text": str(item.text),
                        "start": float(item.start_time),
                        "end": float(item.end_time),
                    }
                    for item in raw
                ]
                parsed_batch.append(_restore_source_text(units, source_text) if units else [])
            return parsed_batch

        for start in range(0, total, effective_batch):
            slice_indices = active_indices[start : start + effective_batch]
            batch_audios = [self._normalize_audio_arg(audios[i]) for i in slice_indices]
            batch_texts = [texts[i] for i in slice_indices]
            batch_langs = [lang_names[i] for i in slice_indices]
            try:
                raw_results = aligner.align(
                    audio=batch_audios,
                    text=batch_texts,
                    language=batch_langs,
                )
                if len(raw_results) != len(slice_indices):
                    raise RuntimeError(
                        f"Forced alignment batch returned {len(raw_results)} results for {len(slice_indices)} inputs"
                    )
                converted = _convert_results(raw_results, batch_texts)
            except Exception as exc:
                if len(slice_indices) == 1:
                    raise
                logger.warning(
                    "Forced alignment batch of %d failed (%s); falling back to per-segment alignment",
                    len(slice_indices),
                    exc,
                )
                converted = []
                for audio_item, text_item, lang_item in zip(batch_audios, batch_texts, batch_langs):
                    single_raw = aligner.align(
                        audio=audio_item,
                        text=text_item,
                        language=lang_item,
                    )
                    converted.append(
                        _convert_results([single_raw[0]], [text_item])[0] if single_raw else []
                    )

            for idx, restored in zip(slice_indices, converted):
                outputs[idx] = restored
            completed += len(slice_indices)
            if progress_callback:
                progress_callback(completed, total)

        return outputs

    def _get(self, model_path: str | Path, device: str) -> Any:
        resolved = Path(model_path).expanduser().resolve()
        if not resolved.is_dir():
            raise FileNotFoundError(f"Qwen3 ForcedAligner model not found: {resolved}")
        requested_device = device or "auto"
        requested_key = (str(resolved), requested_device)
        with self._lock:
            if self._aligner is not None and self._requested_key == requested_key:
                return self._aligner
        normalized_device = resolve_compute_device(requested_device, "torch", detect_compute_capabilities())
        key = (str(resolved), normalized_device)
        with self._lock:
            if self._aligner is not None and self._key == key:
                self._requested_key = requested_key
                return self._aligner
            self.release()
            torch, aligner_class = _import_aligner()
            dtype = torch.bfloat16 if normalized_device.startswith("cuda") else torch.float32
            logger.info(
                "Loading Qwen3 ForcedAligner %s on %s",
                resolved,
                normalized_device,
            )
            self._aligner = aligner_class.from_pretrained(
                str(resolved),
                dtype=dtype,
                device_map=normalized_device,
            )
            self._key = key
            self._requested_key = requested_key
            return self._aligner

    def release(self) -> None:
        with self._lock:
            if self._aligner is None:
                return
            self._aligner = None
            self._key = None
            self._requested_key = None
            gc.collect()
            try:
                import torch

                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except ImportError:
                pass



_runtime = QwenForcedAlignerRuntime()


def _restore_source_text(units: list[dict[str, Any]], text: str) -> list[dict[str, Any]]:
    """Restore punctuation removed by the aligner's word tokenizer.

    Keep acoustic boundaries while retaining ASR sentence endings for cue merging.
    """
    positions = [i for i, char in enumerate(text) if char.isalnum() or char == "'"]
    normalized = "".join(text[i] for i in positions)
    tokens = ["".join(c for c in unit["text"] if c.isalnum() or c == "'") for unit in units]
    if "".join(tokens) != normalized:
        raise RuntimeError("Forced alignment tokens do not match the source transcript")
    restored = []
    cursor = 0
    for unit, token in zip(units, tokens):
        if not token:
            continue
        start = 0 if cursor == 0 else positions[cursor]
        cursor += len(token)
        end = positions[cursor] if cursor < len(positions) else len(text)
        restored.append({**unit, "text": text[start:end].strip()})
    return restored


def get_qwen_forced_aligner() -> QwenForcedAlignerRuntime:
    return _runtime


def release_qwen_forced_aligner() -> None:
    _runtime.release()
