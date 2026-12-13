import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.core.model_router import EndpointBinding
from app.services.analysis.participant_evidence import frame_times, validate_participant_report
from app.services.analysis.vlm import VLMService


def test_frame_coverage_and_maximum():
    assert frame_times(1000) == [8, 500, 900]
    assert frame_times(1000, supplement=True, replace_intro=True) == [8, 500, 900, 45, 250, 750]
    assert len(frame_times(0.1, supplement=True)) == 1
    assert frame_times(float('nan')) == []


def test_reject_invented_quote_and_keep_visual_evidence_separate():
    result = validate_participant_report(json.dumps({
        "participants": [
            {"name": "Alice", "evidence": [{"source": "frame:8", "quote": "Host Alice"}]},
            {"name": "Bob", "evidence": [{"source": "metadata.description", "quote": "Guest Bob"}]},
        ], "count_estimate": 2,
    }), [{"id": "frame:8"}], {"metadata": {"description": "An interview"}})
    assert result["status"] == "partial"
    assert result["rejected_names"] == ["Bob"]
    assert result["participants"][0]["evidence"][0]["verification"] == "visual_observation"
    assert "mappings" not in result


def test_all_frames_sent_in_one_request(tmp_path, monkeypatch):
    from PIL import Image
    frames = []
    for i in range(6):
        path = tmp_path / f'{i}.png'
        Image.new('RGB', (50, 30), 'red').save(path)
        frames.append({"id": f"frame:{i}", "time": i, "path": str(path)})
    calls = []
    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason='stop', message=SimpleNamespace(
            content='{"participants":[],"count_estimate":null}'))])
    service = VLMService()
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(service, '_get_client', lambda binding: (client, 'test-vision'))
    binding = EndpointBinding(capability='vision', model='test-vision', api_base='http://localhost:1', api_key='', configured=True)
    report = service.describe_participants(frames, {"metadata": {"title": "访谈"}}, binding)
    assert len(calls) == 1
    content = calls[0]['messages'][1]['content']
    assert sum(x['type'] == 'image_url' for x in content) == 6
    assert len(report['images']) == 6
    with pytest.raises(ValueError, match='预算'):
        service.describe_participants(frames, {"evidence": 'x' * 12001}, binding)
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_audio_only_podcast_collects_text_participant_evidence_without_vlm(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock
    from app.core.pipeline_steps import participant_evidence as step_module
    from app.core.pipeline_steps import state as state_module

    audio = tmp_path / "episode.mp3"
    audio.write_bytes(b"mp3")
    srt = "1\n00:00:00,000 --> 00:00:03,000\n[SPEAKER_00] 欢迎收听播客，我是曲凯，今天邀请了孟繁青。\n"
    ctx = SimpleNamespace(
        task=SimpleNamespace(id="task-audio", options={}),
        done=set(),
        task_dir=tmp_path,
        metadata=SimpleNamespace(
            file_path=str(audio),
            duration_seconds=3600,
            platform="xiaoyuzhou",
            uploader="42章经",
            title="对谈孟繁青",
            description="主持人：曲凯；嘉宾：孟繁青",
            extra={},
        ),
        source_context={
            "content_type": "podcast_interview",
            "speaker_candidates": [
                {"name": "曲凯", "role": "host", "evidence": "description", "confidence": 0.98},
                {"name": "孟繁青", "role": "guest", "evidence": "description", "confidence": 0.98},
            ],
            "speaker_count_hint": {"exact": 2, "confidence": 0.97},
        },
        srt=srt,
        recognition_segments=[{"speaker": "SPEAKER_00", "text": "..."}],
    )

    monkeypatch.setattr(state_module, "_raise_if_cancelled", AsyncMock())
    monkeypatch.setattr(
        step_module,
        "extract_identity_evidence",
        AsyncMock(return_value={
            "status": "completed",
            "evidence": [{"index": 1, "timestamp": "00:00:00,000", "quote": "我是曲凯，今天邀请了孟繁青", "kind": "intro"}],
            "failed_windows": [],
        }),
    )
    monkeypatch.setattr(step_module, "_extract_frame", lambda *a, **k: pytest.fail("must not run ffmpeg"))

    await step_module.prepare_participant_evidence(ctx)
    pe = ctx.metadata.extra["participant_evidence"]
    assert pe["status"] == "completed"
    assert pe["count_estimate"] == 2
    assert pe["roster_complete"] is True
    assert [p["name"] for p in pe["participants"]] == ["曲凯", "孟繁青"]


@pytest.mark.parametrize("counts,wide,offscreen,confidence,expected", [
    ([2, 1, 2], [True, False, True], False, .94, 2),
    ([2, 2, 2], [True, True, True], True, .94, None),
    ([3, 2, 2], [False, True, True], False, .94, None),
    ([2, 2, 2], [True, False, False], False, .99, None),
    ([1, 1, 1], [True, True, True], False, .99, None),
    ([2, 2, 2], [True, True, True], False, .7, None),
    ([2, 3, 2], [True, True, True], False, .99, None),
])
def test_speaker_limit_requires_consistent_wide_shots(counts, wide, offscreen, confidence, expected):
    from app.services.analysis.participant_evidence import validate_speaker_count
    frames = [{"id": str(i), "time": i} for i in range(3)]
    report = {
        "frames": [{"id": str(i), "speakers": counts[i], "wide": wide[i]} for i in range(3)],
        "stable_group": True, "offscreen_possible": offscreen, "confidence": confidence,
    }
    assert validate_speaker_count(json.dumps(report), frames)["max_speakers"] == expected
    report["frames"][2]["id"] = "0"
    with pytest.raises(ValueError):
        validate_speaker_count(json.dumps(report), frames)
