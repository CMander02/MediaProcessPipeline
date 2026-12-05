"""Regression tests for Batch 3A local LLM runtime and polish throughput optimizations."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.core.model_router import resolve_llm_binding, resolve_vlm_binding  # noqa: E402
from app.core.settings import RuntimeSettings  # noqa: E402
from app.services.analysis import llm as llm_module  # noqa: E402
from app.services.analysis import local_llm_runtime as runtime_module  # noqa: E402
from app.services.analysis.llm import LLMService  # noqa: E402
from app.services.analysis.prompts.polish import (  # noqa: E402
    POLISH_RESPONSE_SCHEMA,
    get_polish_prompt,
)
from app.services.analysis.transcript_outputs import _parse_polish_response  # noqa: E402


def test_local_text_binding_omits_mmproj_and_enables_kv_unified_and_n_batch():
    settings = RuntimeSettings(
        llm_provider="local",
        local_llm_engine="llama_cpp",
        local_llm_model_path="D:/models/qwen.gguf",
        local_llm_mmproj_path="D:/models/mmproj.gguf",
        local_llm_n_ctx=16384,
        local_llm_n_batch=512,
        local_llm_concurrency=8,
        runtime_model_bindings={
            "vision": {"provider_id": "local", "model_id": "Qwen", "capability": "vision"}
        },
    )

    for stage in ("polish", "analyze", "summary", "mindmap", "speaker_review"):
        binding = resolve_llm_binding(settings, stage=stage)
        assert binding.request_kwargs["mmproj_path"] == ""
        assert binding.request_kwargs["kv_unified"] is True
        assert binding.request_kwargs["n_batch"] == 512

    vlm = resolve_vlm_binding(settings)
    assert vlm.request_kwargs["mmproj_path"] == "D:/models/mmproj.gguf"
    assert vlm.request_kwargs["kv_unified"] is True
    assert vlm.request_kwargs["n_batch"] == 512


def test_local_llama_server_passes_kv_unified_and_batch_flags(tmp_path, monkeypatch):
    binary = tmp_path / "llama-server.exe"
    model = tmp_path / "qwen.gguf"
    binary.write_bytes(b"bin")
    model.write_bytes(b"gguf")

    spawned: list[list[str]] = []

    class FakeProc:
        def poll(self):
            return None

        def terminate(self):
            pass

        def wait(self, timeout=10):
            return 0

    def fake_popen(args, **kwargs):
        spawned.append(list(args))
        return FakeProc()

    monkeypatch.setattr(runtime_module.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(
        runtime_module, "get_workspace_paths", lambda: SimpleNamespace(logs=tmp_path / "logs")
    )

    runtime = runtime_module.LocalLlamaCppRuntime()
    monkeypatch.setattr(runtime, "_free_port", lambda: 19099)
    monkeypatch.setattr(runtime, "_wait_until_ready", lambda _t: None)

    config = {
        "binary_path": str(binary),
        "model_path": str(model),
        "mmproj_path": "",
        "device": "cpu",
        "ctx": 16384,
        "parallel": 8,
        "n_batch": 512,
        "kv_unified": True,
        "alias": "Qwen3.5-4B",
    }
    try:
        runtime.ensure(config)
    finally:
        runtime.stop()

    args = spawned[0]
    assert "--kv-unified" in args
    assert "--mmproj" not in args
    # Unified KV caps total context at 2 * ctx (32768) instead of 8 * 16384 (131072).
    assert args[args.index("-c") + 1] == "32768"
    assert args[args.index("-np") + 1] == "8"
    assert args[args.index("-b") + 1] == "2048"
    assert args[args.index("-ub") + 1] == "512"


def test_polish_prompt_places_static_prefix_and_video_metadata_before_chunk_fields():
    p1 = get_polish_prompt(
        text="1\n00:00:00,000 --> 00:00:02,000\n第一句",
        language="zh",
        content_type="访谈",
        main_topics=["性能优化"],
        keywords=["KV Cache"],
        proper_nouns=["llama.cpp"],
        entities=[{"canonical": "llama.cpp", "aliases": ["拉玛"]}],
        speaker_ids=["SPEAKER_00"],
        timeline_context="0s 开场",
    )
    p2 = get_polish_prompt(
        text="25\n00:01:00,000 --> 00:01:02,000\n第二十五句",
        language="zh",
        content_type="访谈",
        main_topics=["性能优化"],
        keywords=["KV Cache"],
        proper_nouns=["llama.cpp"],
        entities=[{"canonical": "llama.cpp", "aliases": ["拉玛"]}],
        speaker_ids=["SPEAKER_01"],
        timeline_context="60s 深入分析",
    )

    shared_end = p1.index("## 本片段约束")
    assert shared_end > 600
    assert p1[:shared_end] == p2[:shared_end]
    assert "## 待润色的字幕片段\n" in p1
    assert "\n\n请直接" in p1
    assert '"timestamp"' not in p1[:shared_end]


def test_parse_polish_response_restores_timestamps_from_compact_index_text_objects():
    original = [
        {"index": 1, "timestamp": "00:00:00,000 --> 00:00:02,000", "text": "嗯第一句"},
        {"index": 2, "timestamp": "00:00:02,000 --> 00:00:04,500", "text": "呃第二句"},
    ]
    compact_json = json.dumps(
        [
            {"index": 1, "text": "第一句，"},
            {"index": 2, "text": "第二句。"},
        ],
        ensure_ascii=False,
    )

    parsed = _parse_polish_response(compact_json, original)
    assert parsed == [
        {"index": 1, "timestamp": "00:00:00,000 --> 00:00:02,000", "text": "第一句，"},
        {"index": 2, "timestamp": "00:00:02,000 --> 00:00:04,500", "text": "第二句。"},
    ]

    # Also verify relaxed regex recovery on trailing garbage without timestamps
    noisy = 'prefix [{"index": 1, "text": "第一句，"}, {"index": 2, "text": "第二句。"} broken'
    parsed_noisy = _parse_polish_response(noisy, original)
    assert parsed_noisy == parsed


@pytest.mark.asyncio
async def test_polish_passes_schema_and_local_llama_cpp_enables_cache_prompt(monkeypatch):
    captured: list[dict] = []
    response = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content='[{"index": 1, "text": "你好。"}]'),
                finish_reason="stop",
            )
        ],
        usage=SimpleNamespace(prompt_tokens=200, completion_tokens=20),
    )

    async def fake_create(**kwargs):
        captured.append(kwargs)
        return response

    class FakeClient:
        chat = SimpleNamespace(completions=SimpleNamespace(create=fake_create))

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

    monkeypatch.setattr(
        "app.services.analysis._openai_client.make_async_openai_client",
        lambda *args, **kwargs: FakeClient(),
    )
    monkeypatch.setattr(
        "app.services.analysis.local_llm_runtime.get_local_llm_runtime",
        lambda: SimpleNamespace(ensure=lambda _cfg: "http://localhost:19099"),
    )
    rt = RuntimeSettings(
        llm_provider="local",
        local_llm_engine="llama_cpp",
        local_llm_model_path="qwen.gguf",
        local_llm_concurrency=4,
        llm_polish_concurrency=4,
    )
    monkeypatch.setattr(llm_module, "get_runtime_settings", lambda: rt)

    service = LLMService()
    srt = "1\n00:00:00,000 --> 00:00:02,000\n你好\n"
    out = await service.polish_with_context_parallel(srt, {})
    assert "你好。" in out
    assert "00:00:00,000 --> 00:00:02,000" in out
    assert len(captured) == 1
    req = captured[0]
    assert req["response_format"] == {"type": "json_object", "schema": POLISH_RESPONSE_SCHEMA}
    assert req["extra_body"]["cache_prompt"] is True
    assert req["extra_body"]["chat_template_kwargs"] == {"enable_thinking": False}


def test_stage_concurrency_uses_parallel_slots_for_local_llama_cpp(monkeypatch):
    service = LLMService()
    monkeypatch.setattr(service, "_effective_provider", lambda _o="": "local")

    monkeypatch.setattr(
        llm_module,
        "get_runtime_settings",
        lambda: SimpleNamespace(local_llm_engine="llama_cpp", local_llm_concurrency=8),
    )
    assert service._stage_concurrency("", 8) == 4
    assert service._stage_concurrency("", 2) == 2

    monkeypatch.setattr(
        llm_module,
        "get_runtime_settings",
        lambda: SimpleNamespace(local_llm_engine="transformers", local_llm_concurrency=8),
    )
    assert service._stage_concurrency("", 8) == 1
