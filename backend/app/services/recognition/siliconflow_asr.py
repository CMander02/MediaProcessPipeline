"""Compatibility entry point for the shared cloud transcription service."""

from app.services.recognition.chunking import ASRChunker, AudioChunk
from app.services.recognition.cloud_asr import CloudASRService


class SiliconFlowASRService(CloudASRService):
    def __init__(self):
        super().__init__("siliconflow")

    def _probe_duration(self, audio_path: str) -> float:
        return ASRChunker().probe_duration(audio_path)

    def _export_chunk_ffmpeg(self, audio_path: str, chunk: dict, output_path: str) -> None:
        ASRChunker().export_wav(audio_path, AudioChunk(chunk["start"], chunk["end"]), output_path)

    def get_pyannote_pipeline(self):
        return None

    def get_last_diarization(self):
        return None, None

    def release(self):
        pass


_service: SiliconFlowASRService | None = None


def get_siliconflow_service() -> SiliconFlowASRService:
    global _service
    if _service is None:
        _service = SiliconFlowASRService()
    return _service


def release_siliconflow_service() -> None:
    global _service
    _service = None
