import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.services.analysis import llm as llm_module  # noqa: E402
from app.services.analysis.llm import LLMService  # noqa: E402
from app.services.analysis.transcript_outputs import (  # noqa: E402
    _polish_response_needs_punctuation,
)


def _srt_segment(index: int, text: str) -> dict[str, object]:
    start = index - 1
    return {
        "index": index,
        "timestamp": f"00:00:{start:02d},000 --> 00:00:{index:02d},000",
        "text": text,
    }


def _srt(segments: list[dict[str, object]]) -> str:
    return "\n\n".join(
        f"{segment['index']}\n{segment['timestamp']}\n{segment['text']}"
        for segment in segments
    )


@pytest.mark.asyncio
async def test_polish_uses_cli_transport_and_batch_size_with_legacy_local_setting(monkeypatch):
    from app.core.settings import RuntimeSettings
    from app.services.analysis import coding_plan_cli

    settings = RuntimeSettings(
        polish_provider="local",
        local_llm_model_path="",
        runtime_model_bindings={
            "polish": {"provider_id": "codex-oauth", "model_id": "example", "capability": "llm"},
        },
        providers=[{
            "id": "codex-oauth", "provider_type": "codex_oauth", "enabled": True,
            "models": [{
                "id": "codex-oauth:example", "model_id": "example", "enabled": True,
                "model_type": "llm", "capabilities": ["llm"],
            }],
        }],
        llm_polish_concurrency=1,
    )
    service = LLMService()
    segments = [_srt_segment(i, f"cue-{i}。") for i in range(1, 31)]
    batches = []

    async def fake_cli(kind, *, model, prompt, **kwargs):
        assert (kind, model) == ("codex_oauth", "example")
        ids = {int(i) for i in re.findall(r"cue-(\d+)", prompt)}
        batches.append(ids)
        return json.dumps([s for s in segments if s["index"] in ids], ensure_ascii=False)

    monkeypatch.setattr(llm_module, "get_runtime_settings", lambda: settings)
    monkeypatch.setattr(coding_plan_cli, "call_coding_plan_cli", fake_cli)
    monkeypatch.setattr(
        llm_module, "_get_litellm_params", lambda **_: pytest.fail("wrong transport")
    )

    await service.polish(_srt(segments))
    assert len(batches) == 2
    assert max(map(len, batches)) == 24
    assert set.union(*batches) == set(range(1, 31))

    # Other callers can still explicitly request a local model that is absent.
    await service._call("cue-1", provider_override="local", stage="polish")
    assert batches[-1] == {1}


def test_polish_separates_user_spellings_from_inferred_homophones():
    from app.core.pipeline_steps.postprocess import _polish_context
    from app.services.analysis.prompts.polish import get_polish_prompt

    ctx = SimpleNamespace(
        task=SimpleNamespace(options={"hotwords": ["青禾社区", " 林工 ", "林工"]}),
        metadata=SimpleNamespace(extra={}),
        analysis={"language": "zh", "proper_nouns": ["清河社区", "青禾社区", "临工"]},
        source_context=None,
    )
    context = _polish_context(ctx)
    assert context["proper_nouns"] == ["青禾社区", "林工", "清河社区", "临工"]
    assert context["user_hotwords"] == ["青禾社区", "林工"]
    assert "user_hotwords" not in ctx.analysis
    prompt = get_polish_prompt("临工到清河社区检查", **context)
    assert "自动提取的候选词: 清河社区, 临工" in prompt
    assert "用户提供的热词（仅作拼写依据）: 青禾社区, 林工" in prompt

    ctx.task.options = {}
    assert "user_hotwords" not in _polish_context(ctx)
    assert "用户提供的热词" not in get_polish_prompt("原话", proper_nouns=["临工"])


@pytest.mark.parametrize("suffix, needs_retry", [
    ("、甲、乙、丙", True),
    (" GPT4.5 self.warming", True),
    ("，", True),
    ("，。", False),
])
def test_polish_punctuation_coverage_counts_clause_and_sentence_boundaries(suffix, needs_retry):
    original = [_srt_segment(1, "这" * 160)]
    response = [{**original[0], "text": original[0]["text"] + suffix}]

    assert _polish_response_needs_punctuation(response, original) is needs_retry


def test_empty_polish_response_is_a_coverage_issue():
    original = [_srt_segment(1, "这" * 160)]

    assert _polish_response_needs_punctuation([], original) is False


def test_polish_constraints_restore_cue_fields_and_prevent_speaker_invention():
    service = LLMService()
    original = [
        {
            "index": 1,
            "timestamp": "00:00:00,000 --> 00:00:01,000",
            "text": "Evolvent 发布成果",
        },
        {
            "index": 2,
            "timestamp": "00:00:01,000 --> 00:00:02,000",
            "text": "[SPEAKER_00] 原始内容",
        },
    ]
    polished = [
        {
            "index": 1,
            "timestamp": "00:09:00,000 --> 00:09:01,000",
            "text": "[主持人] Evolvent 发布了成果。",
        },
        {
            "index": 2,
            "timestamp": "00:09:01,000 --> 00:09:02,000",
            "text": "[嘉宾] 润色内容。",
        },
    ]
    context = {
        "entities": [
            {
                "canonical": "Evolvent AI",
                "aliases": ["Evolvent"],
                "type": "organization",
                "evidence": "title",
            }
        ]
    }

    constrained = service._enforce_polish_constraints(polished, original, context)

    assert constrained[0] == {
        "index": 1,
        "timestamp": original[0]["timestamp"],
        "text": "Evolvent AI 发布了成果。",
    }
    assert constrained[1]["timestamp"] == original[1]["timestamp"]
    assert constrained[1]["text"] == "[SPEAKER_00] 润色内容。"


@pytest.mark.parametrize("source, changed", [
    ("沒有這種感覺，對", "這種感覺，對。"),
    ("It is not ready.", "It is ready."),
    ("只能放三天，温度保持在 2.5 度", "只能放三天，温度保持在 25 度。"),
    ("他们使用 BF 训练模型", "他们使用 BF16 训练模型。"),
    ("每次只发送这一段字幕", "每次只发送这一段字幕，每次只发送这一段字幕。"),
])
def test_polish_repairs_changes_to_facts_and_new_repetition(source, changed):
    from app.services.analysis.transcript_outputs import _valid_polished_segments

    row = _srt_segment(1, "[A] " + source)
    assert _valid_polished_segments([{**row, "text": "[A] " + changed}], [row]) == []
    assert _valid_polished_segments([{**row, "text": "[A] " + source + "！"}], [row])


def test_polish_keeps_real_replies_and_punctuation_repair_cannot_rewrite():
    from app.services.analysis.transcript_outputs import _valid_polished_segments

    raw = [_srt_segment(1, "[A] 非常重要非常重要"), _srt_segment(2, "[B] 非常重要非常重要")]
    punctuation = [{**r, "text": r["text"] + "！"} for r in raw]
    assert _valid_polished_segments(punctuation, raw, punctuation_only=True) == punctuation
    assert _valid_polished_segments(
        [{**raw[0], "text": "[A] 非常重要。"}], raw, punctuation_only=True,
    ) == []


@pytest.mark.asyncio
async def test_polish_repairs_shifted_text_even_when_all_indexes_are_present(monkeypatch):
    service = LLMService()
    raw = [
        _srt_segment(1, "[甲] 前半句还没说完"),
        _srt_segment(2, "[乙] 后面才开始讨论标点恢复"),
        _srt_segment(3, "[甲] 对"),
    ]
    requests = []

    async def fake_call(prompt, **kwargs):
        batch = service._parse_srt(
            prompt.split("## 待润色的字幕片段\n", 1)[1].split("\n\n请直接", 1)[0]
        )
        requests.append([row["index"] for row in batch])
        if len(requests) == 1:
            return json.dumps([
                {**raw[0], "text": "[甲] 前半句还没说完，后面才开始讨论标点恢复。"},
                {**raw[1], "text": "[乙] 对。"},
                {**raw[2], "text": "[甲] 对。"},
            ], ensure_ascii=False)
        return "[]"  # failed repair must retain the source, never the shifted text

    monkeypatch.setattr(service, "_call", fake_call)
    polished = await service.polish_with_context_parallel(_srt(raw), {})
    assert requests == [[1, 2, 3], [1, 2]]
    assert polished.count("后面才开始讨论标点恢复") == 1
    assert "[乙] 后面才开始讨论标点恢复" in polished


def test_parse_polish_response_accepts_concatenated_json_strings():
    service = LLMService()
    original = [_srt_segment(1, "原文")]
    response = """[
      {
        "index": 1,
        "timestamp": "00:00:00,000 --> ""00:00:01,000",
        "text": "润色" + "结果"
      }
    ]"""

    parsed = service._parse_polish_response(response, original)

    assert parsed == [
        {
            "index": 1,
            "timestamp": "00:00:00,000 --> 00:00:01,000",
            "text": "润色结果",
        }
    ]


def test_parse_polish_response_repairs_rogue_timestamp_quote():
    service = LLMService()
    response = """[
      {
        "index": 1,
        "timestamp": "00:00:00,000 --> "00:00:01,000",
        "text": "润色结果"
      }
    ]"""

    parsed = service._parse_polish_response(response, [])

    assert parsed[0]["timestamp"] == "00:00:00,000 --> 00:00:01,000"


def test_parse_polish_response_repairs_missing_timestamp_quote():
    service = LLMService()
    response = """[
      {
        "index": 1,
        "timestamp": "00:00:00,000 --> 00:00:01,000,"text": "润色结果"
      }
    ]"""

    parsed = service._parse_polish_response(response, [])

    assert parsed == [
        {
            "index": 1,
            "timestamp": "00:00:00,000 --> 00:00:01,000",
            "text": "润色结果",
        }
    ]


def test_parse_polish_response_recovers_items_from_mixed_timestamp_damage():
    service = LLMService()
    response = """[
      {"index": 1, "timestamp": "00:00:00,000 --> 00:00:01,000", "text": "第一条"},
      {"index": 2, "timestamp": "00:00:01,000 --> "00:00:02,000", "text": "第二条"},
      {"index": 3, "timestamp": "00:00:02,000,"text": "第三条"}
    ]"""

    parsed = service._parse_polish_response(response, [])

    assert [segment["index"] for segment in parsed] == [1, 2, 3]
    assert [segment["text"] for segment in parsed] == ["第一条", "第二条", "第三条"]


@pytest.mark.asyncio
async def test_summary_preserves_source_timeline(monkeypatch):
    service = LLMService()
    source_context = {
        "timeline": [
            {"start": 0, "title": "开场", "source": "derived"},
            {"start": 75, "title": "第一章", "source": "source_chapter"},
        ],
        "entities": [],
    }

    async def fake_call(_prompt, **_kwargs):
        return json.dumps(
            {
                "tldr": "摘要",
                "key_facts": [],
                "action_items": [],
                "topics": [],
                "timeline": [
                    {"start": 75, "title": "模型改写的标题", "summary": "章节摘要"}
                ],
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(service, "_call", fake_call)
    result = await service.summarize("正文", source_context=source_context)

    assert [(item["start"], item["title"]) for item in result["timeline"]] == [
        (0, "开场"),
        (75, "第一章"),
    ]
    assert result["timeline"][1]["summary"] == "章节摘要"


@pytest.mark.asyncio
async def test_long_summary_maps_each_source_chapter_before_reduce(monkeypatch):
    service = LLMService()
    source_context = {
        "timeline": [
            {"start": 0, "title": "开场", "source": "derived"},
            {"start": 60, "title": "第一章", "source": "source_chapter"},
        ],
        "entities": [],
    }
    long_srt = (
        "1\n00:00:00,000 --> 00:00:59,000\n" + "甲" * 8000 + "\n\n"
        "2\n00:01:00,000 --> 00:02:00,000\n" + "乙" * 8000
    )
    calls = []

    async def fake_call(prompt, **_kwargs):
        calls.append(prompt)
        return json.dumps(
            {
                "tldr": "章节摘要",
                "key_facts": ["事实"],
                "action_items": [],
                "topics": ["主题"],
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(service, "_call", fake_call)
    result = await service.summarize(long_srt, source_context=source_context)

    # Large chapters may need several bounded excerpts before the final reduce.
    assert len(calls) >= 3
    assert any("甲" in prompt for prompt in calls)
    assert any("乙" in prompt for prompt in calls)
    assert [(item["start"], item["title"]) for item in result["timeline"]] == [
        (0, "开场"),
        (60, "第一章"),
    ]
    assert all(item["summary"] == "章节摘要" for item in result["timeline"])


@pytest.mark.asyncio
async def test_parallel_polish_retries_only_transiently_failed_chunk(monkeypatch):
    service = LLMService()
    segments = [_srt_segment(index, f"cue-{index}") for index in range(1, 7)]
    chunks = [segments[0:2], segments[2:4], segments[4:6]]
    calls = [0, 0, 0]

    monkeypatch.setattr(service, "_effective_provider", lambda _override="": "deepseek")
    monkeypatch.setattr(
        llm_module,
        "get_runtime_settings",
        lambda: SimpleNamespace(llm_polish_concurrency=2),
    )

    async def fake_call(prompt, **_kwargs):
        chunk_index = next(
            index for index, chunk in enumerate(chunks) if str(chunk[0]["text"]) in prompt
        )
        calls[chunk_index] += 1
        if chunk_index == 1 and calls[chunk_index] == 1:
            raise TimeoutError("temporary timeout")
        return json.dumps(chunks[chunk_index], ensure_ascii=False)

    monkeypatch.setattr(service, "_call", fake_call)

    polished = await service.polish_with_context_parallel(
        _srt(segments),
        {},
        chunk_size=2,
        overlap=0,
        max_concurrency=2,
    )

    assert calls == [1, 2, 1]
    assert all(polished.count(f"cue-{index}") == 1 for index in range(1, 7))


@pytest.mark.asyncio
async def test_kimi_polish_bounds_chunk_size_and_overlap(monkeypatch):
    service = LLMService()
    segments = [_srt_segment(index, f"cue-{index}") for index in range(1, 51)]
    calls: list[list[int]] = []

    monkeypatch.setattr(service, "_effective_provider", lambda _override="": "kimi-oauth")
    monkeypatch.setattr(
        llm_module,
        "get_runtime_settings",
        lambda: SimpleNamespace(llm_polish_concurrency=4),
    )

    async def fake_call(prompt, **_kwargs):
        cue_ids = {int(value) for value in re.findall(r"cue-(\d+)", prompt)}
        selected = [segment for segment in segments if int(segment["index"]) in cue_ids]
        calls.append([int(segment["index"]) for segment in selected])
        return json.dumps(selected, ensure_ascii=False)

    monkeypatch.setattr(service, "_call", fake_call)

    polished = await service.polish_with_context_parallel(
        _srt(segments),
        {},
        chunk_size=64,
        overlap=16,
        max_concurrency=8,
        provider_override="kimi-oauth",
    )

    assert calls == [
        list(range(1, 25)),
        list(range(21, 45)),
        list(range(41, 51)),
    ]
    assert [segment["text"] for segment in service._parse_srt(polished)] == [
        f"cue-{index}" for index in range(1, 51)
    ]


@pytest.mark.asyncio
async def test_parallel_polish_retries_severely_incomplete_response(monkeypatch):
    service = LLMService()
    segments = [_srt_segment(index, f"cue-{index}") for index in range(1, 5)]
    calls = 0

    monkeypatch.setattr(service, "_effective_provider", lambda _override="": "deepseek")
    monkeypatch.setattr(
        llm_module,
        "get_runtime_settings",
        lambda: SimpleNamespace(llm_polish_concurrency=1),
    )

    async def fake_call(_prompt, **_kwargs):
        nonlocal calls
        calls += 1
        returned = segments[:3] if calls == 1 else segments
        return json.dumps(returned, ensure_ascii=False)

    monkeypatch.setattr(service, "_call", fake_call)

    polished = await service.polish_with_context_parallel(
        _srt(segments),
        {},
        chunk_size=4,
        overlap=0,
        max_concurrency=1,
    )

    assert calls == 2
    assert all(polished.count(f"cue-{index}") == 1 for index in range(1, 5))


@pytest.mark.asyncio
async def test_parallel_polish_does_not_duplicate_an_overlap_only_tail(monkeypatch):
    service = LLMService()
    segments = [_srt_segment(index, f"cue-{index}.") for index in range(1, 24)]
    monkeypatch.setattr(service, "_effective_provider", lambda _override="": "local")
    monkeypatch.setattr(llm_module, "get_runtime_settings", lambda: SimpleNamespace(
        llm_polish_concurrency=2, local_llm_engine="llama_cpp", local_llm_concurrency=2,
    ))
    calls = []

    async def fake_call(prompt, **_kwargs):
        calls.append(prompt)
        return json.dumps(segments, ensure_ascii=False)

    monkeypatch.setattr(service, "_call", fake_call)
    polished = await service.polish_with_context_parallel(_srt(segments), {})
    assert len(calls) == 1
    assert len(service._parse_srt(polished)) == len(segments)


@pytest.mark.asyncio
async def test_parallel_polish_reports_failure_after_retry_is_exhausted(monkeypatch):
    service = LLMService()
    segments = [_srt_segment(index, f"cue-{index}") for index in range(1, 5)]
    calls = 0

    monkeypatch.setattr(service, "_effective_provider", lambda _override="": "deepseek")
    monkeypatch.setattr(
        llm_module,
        "get_runtime_settings",
        lambda: SimpleNamespace(llm_polish_concurrency=1),
    )

    async def fake_call(prompt, **_kwargs):
        nonlocal calls
        if "cue-3" in prompt:
            calls += 1
            raise ConnectionError("proxy unavailable")
        return json.dumps(segments[0:2], ensure_ascii=False)

    monkeypatch.setattr(service, "_call", fake_call)

    with pytest.raises(RuntimeError, match="字幕润色第 2 批重试失败"):
        await service.polish_with_context_parallel(
            _srt(segments),
            {},
            chunk_size=2,
            overlap=0,
            max_concurrency=1,
        )

    assert calls == 2


@pytest.mark.asyncio
async def test_parallel_polish_repairs_duplicates_and_empty_bodies(monkeypatch):
    service = LLMService()
    segments = [_srt_segment(index, f"cue-{index}.") for index in range(1, 5)]
    requests = []
    monkeypatch.setattr(service, "_effective_provider", lambda _override="": "deepseek")
    monkeypatch.setattr(
        llm_module, "get_runtime_settings", lambda: SimpleNamespace(llm_polish_concurrency=1),
    )

    async def fake_call(prompt, **_kwargs):
        batch = service._parse_srt(
            prompt.split("## 待润色的字幕片段\n", 1)[1].split("\n\n请直接", 1)[0]
        )
        requests.append([segment["index"] for segment in batch])
        if len(requests) == 1:
            return json.dumps([
                segments[0], segments[0],
                {**segments[2], "text": "[Guest]"},
                {**segments[3], "text": ""},
            ])
        assert "补修字幕" in prompt
        assert "每个原始 index 必须完整、唯一地出现一次" in prompt
        assert "禁止空字符串或仅说话人标签" in prompt
        return json.dumps(batch)

    monkeypatch.setattr(service, "_call", fake_call)
    polished = await service.polish_with_context_parallel(_srt(segments), {})

    assert requests == [[1, 2, 3, 4], [1, 2, 3, 4]]
    assert all(polished.count(f"cue-{index}.") == 1 for index in range(1, 5))


@pytest.mark.asyncio
async def test_parallel_polish_retries_only_missing_cues_in_small_batches(monkeypatch):
    service = LLMService()
    segments = [_srt_segment(index, f"cue-{index}.") for index in range(1, 20)]
    requests = []
    monkeypatch.setattr(service, "_effective_provider", lambda _override="": "deepseek")
    monkeypatch.setattr(
        llm_module, "get_runtime_settings", lambda: SimpleNamespace(llm_polish_concurrency=1),
    )

    async def fake_call(prompt, **_kwargs):
        batch = service._parse_srt(
            prompt.split("## 待润色的字幕片段\n", 1)[1].split("\n\n请直接", 1)[0]
        )
        requests.append([segment["index"] for segment in batch])
        return json.dumps(batch[:1] if len(requests) == 1 else batch)

    monkeypatch.setattr(service, "_call", fake_call)
    polished = await service.polish_with_context_parallel(_srt(segments), {})

    assert requests[1:] == [list(range(2, 10)), list(range(10, 18)), [18, 19]]
    assert all(polished.count(f"cue-{index}.") == 1 for index in range(1, 20))


@pytest.mark.asyncio
async def test_parallel_polish_preserves_original_after_incomplete_repair(monkeypatch):
    service = LLMService()
    segments = [_srt_segment(index, f"cue-{index}.") for index in range(1, 3)]
    monkeypatch.setattr(service, "_effective_provider", lambda _override="": "deepseek")
    monkeypatch.setattr(
        llm_module, "get_runtime_settings", lambda: SimpleNamespace(llm_polish_concurrency=1),
    )

    async def fake_call(_prompt, **_kwargs):
        return json.dumps([segments[0]])

    monkeypatch.setattr(service, "_call", fake_call)
    polished = await service.polish_with_context_parallel(_srt(segments), {})

    assert [segment["text"] for segment in service._parse_srt(polished)] == [
        "cue-1.", "cue-2.",
    ]


@pytest.mark.asyncio
async def test_parallel_polish_keeps_body_when_punctuation_repair_is_incomplete(monkeypatch):
    service = LLMService()
    segments = [_srt_segment(index, f"这是第{index}条完整的字幕正文") for index in range(1, 25)]
    requests = []
    monkeypatch.setattr(service, "_effective_provider", lambda _override="": "deepseek")
    monkeypatch.setattr(
        llm_module, "get_runtime_settings", lambda: SimpleNamespace(llm_polish_concurrency=1),
    )

    async def fake_call(prompt, **_kwargs):
        batch = service._parse_srt(
            prompt.split("## 待润色的字幕片段\n", 1)[1].split("\n\n请直接", 1)[0]
        )
        requests.append([segment["index"] for segment in batch])
        if len(requests) == 1:
            return json.dumps(batch[:8], ensure_ascii=False)
        if "本次只补充" in prompt:
            return "[]"
        return json.dumps(batch, ensure_ascii=False)

    monkeypatch.setattr(service, "_call", fake_call)
    polished = await service.polish_with_context_parallel(
        _srt(segments), {}, chunk_size=24, overlap=0,
    )

    assert requests == [
        list(range(1, 25)), list(range(9, 17)), list(range(17, 25)), list(range(1, 25)),
    ]
    assert [segment["text"] for segment in service._parse_srt(polished)] == [
        segment["text"] for segment in segments
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text, expected_calls", [("短字幕", 1), ("这是需要补充标点的完整中文内容" * 3, 2)],
)
async def test_parallel_polish_retries_long_unpunctuated_chinese_batches(
    monkeypatch, text, expected_calls,
):
    service = LLMService()
    segments = [_srt_segment(index, text) for index in range(1, 3)]
    calls = 0
    monkeypatch.setattr(service, "_effective_provider", lambda _override="": "deepseek")
    monkeypatch.setattr(
        llm_module, "get_runtime_settings", lambda: SimpleNamespace(llm_polish_concurrency=1),
    )

    async def fake_call(_prompt, **_kwargs):
        nonlocal calls
        calls += 1
        return json.dumps([
            {**segment, "text": segment["text"] + ("。" if calls > 1 else "")}
            for segment in segments
        ], ensure_ascii=False)

    monkeypatch.setattr(service, "_call", fake_call)
    polished = await service.polish_with_context_parallel(_srt(segments), {})

    assert calls == expected_calls
    assert ("。" in polished) == (expected_calls > 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("provider,engine,slots,configured,expected", [
    ("local", "llama_cpp", 8, 8, 8),
    ("local", "llama_cpp", 2, 8, 2),
    ("local", "transformers", 8, 8, 1),
    ("deepseek", "", 2, 3, 3),
    ("custom", "", 2, 8, 8),
    ("kimi-oauth", "", 2, 4, 4),
    ("codex-oauth", "", 2, 8, 8),
])
async def test_polish_obeys_configured_concurrency(
    monkeypatch, provider, engine, slots, configured, expected,
):
    import asyncio

    service = LLMService()
    segments = [_srt_segment(index, f"cue-{index}") for index in range(1, 17)]
    monkeypatch.setattr(service, "_effective_provider", lambda _override="": provider)
    monkeypatch.setattr(llm_module, "get_runtime_settings", lambda: SimpleNamespace(
        llm_polish_concurrency=configured, local_llm_engine=engine, local_llm_concurrency=slots,
    ))
    active = peak = 0

    async def fake_call(prompt, **_kwargs):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        cue_ids = {int(value) for value in re.findall(r"cue-(\d+)", prompt)}
        active -= 1
        return json.dumps([segment for segment in segments if segment["index"] in cue_ids])

    monkeypatch.setattr(service, "_call", fake_call)
    result = await service.polish_with_context_parallel(_srt(segments), {}, chunk_size=1, overlap=0)
    assert peak == expected
    assert service._parse_srt(result) == segments


@pytest.mark.asyncio
async def test_codex_polish_caps_chunk_size_and_splits_on_timeout_with_checkpoint(tmp_path, monkeypatch):
    service = LLMService()
    segments = [_srt_segment(index, f"cue-{index}") for index in range(1, 31)]
    calls: list[list[int]] = []

    monkeypatch.setattr(service, "_effective_provider", lambda _override="": "codex-oauth")
    monkeypatch.setattr(
        llm_module,
        "get_runtime_settings",
        lambda: SimpleNamespace(llm_polish_concurrency=1),
    )

    fail_first_timeout = True

    async def fake_call(prompt, **_kwargs):
        nonlocal fail_first_timeout
        cue_ids = [int(value) for value in re.findall(r"cue-(\d+)", prompt)]
        selected = [segment for segment in segments if int(segment["index"]) in cue_ids]
        calls.append([int(segment["index"]) for segment in selected])
        if len(selected) == 24 and fail_first_timeout:
            fail_first_timeout = False
            raise TimeoutError("timed out after 600s")
        return json.dumps(selected, ensure_ascii=False)

    monkeypatch.setattr(service, "_call", fake_call)
    checkpoint_file = tmp_path / "polish.checkpoint.json"
    polished = await service.polish_with_context_parallel(
        _srt(segments),
        {},
        chunk_size=64,
        overlap=16,
        checkpoint_path=checkpoint_file,
    )

    # First chunk capped to 24 segments; initial 24-seg timed out and split into two 12-seg halves;
    # second chunk started at 24 - 4 = 20 (indices 21..30).
    assert [len(batch) for batch in calls] == [24, 10, 12, 12]
    assert not checkpoint_file.exists()
    assert [segment["text"] for segment in service._parse_srt(polished)] == [
        segment["text"] for segment in segments
    ]


@pytest.mark.asyncio
async def test_polish_resumes_from_disk_checkpoint_without_recomputing_completed_chunks(tmp_path, monkeypatch):
    service = LLMService()
    segments = [_srt_segment(index, f"cue-{index}") for index in range(1, 13)]
    seen_calls: list[list[int]] = []
    checkpoint_file = tmp_path / "polish.checkpoint.json"

    monkeypatch.setattr(service, "_effective_provider", lambda _override="": "deepseek")
    monkeypatch.setattr(
        llm_module,
        "get_runtime_settings",
        lambda: SimpleNamespace(llm_polish_concurrency=1),
    )

    fail_second = True

    async def fake_call(prompt, **_kwargs):
        cue_ids = [int(value) for value in re.findall(r"cue-(\d+)", prompt)]
        selected = [segment for segment in segments if int(segment["index"]) in cue_ids]
        seen_calls.append([int(segment["index"]) for segment in selected])
        if fail_second and 7 in cue_ids:
            raise ConnectionError("network drop")
        return json.dumps(selected, ensure_ascii=False)

    monkeypatch.setattr(service, "_call", fake_call)
    with pytest.raises(RuntimeError, match="重试失败"):
        await service.polish_with_context_parallel(
            _srt(segments),
            {},
            chunk_size=6,
            overlap=0,
            checkpoint_path=checkpoint_file,
        )

    assert checkpoint_file.is_file()
    saved = json.loads(checkpoint_file.read_text(encoding="utf-8"))
    assert "0" in saved["chunks"]

    fail_second = False
    seen_calls.clear()
    resumed = await service.polish_with_context_parallel(
        _srt(segments),
        {},
        chunk_size=6,
        overlap=0,
        checkpoint_path=checkpoint_file,
    )
    assert seen_calls == [list(range(7, 13))]
    assert not checkpoint_file.exists()
    assert [segment["text"] for segment in service._parse_srt(resumed)] == [
        segment["text"] for segment in segments
    ]


def test_summary_requires_valid_json_and_consolidates_repeated_points():
    from app.services.analysis.llm import LLMService

    for bad in ("model unavailable", "{}", '{"tldr": " "}', '{"tldr": "x", "topics": "topic"}'):
        with pytest.raises(ValueError):
            LLMService._validated_summary(bad)
    assert LLMService._validated_summary(
        '{"tldr":"一项发现","key_facts":["依据", " 依据 ", ""]}'
    )["key_facts"] == ["依据"]
