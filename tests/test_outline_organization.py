import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services.analysis.mindmap_outputs import mindmap_markdown_to_timed_tree
from app.services.analysis.outline_organization import (
    organize_outline,
    outline_blocks,
    validate_groups,
)


def sample():
    return "\n".join(
        f"- 原章节{i} [00:00:{i:02d}]\n  - 观点{i}及其限制 [00:00:{i:02d} - 00:01:00]"
        for i in range(1, 13)
    )


def plan():
    return {
        "groups": [
            {"title": "论证", "section_ids": list(range(1, 7))},
            {"title": "实践", "section_ids": list(range(7, 13))},
        ]
    }


def test_organization_preserves_every_original_subtree_and_timestamp():
    async def call(*args, **kwargs):
        return json.dumps(plan(), ensure_ascii=False)

    original = mindmap_markdown_to_timed_tree(sample())
    result, report = asyncio.run(organize_outline(sample(), call, language="zh-CN"))
    tree = mindmap_markdown_to_timed_tree(result)
    assert report["status"] == "organized"
    assert [child for group in tree["children"] for child in group["children"]] == original[
        "children"
    ]


@pytest.mark.parametrize("bad_ids", [[1, 2, 2], [1, 2], [1, 2, 99], [1, True, 3]])
def test_rejects_missing_duplicate_unknown_or_boolean_ids(bad_ids):
    with pytest.raises(ValueError):
        validate_groups(json.dumps({"groups": [{"title": "主题", "section_ids": bad_ids}]}), 3)


def test_repairs_invalid_assignment_once():
    calls = []

    async def call(prompt, **kwargs):
        calls.append(prompt)
        return "{}" if len(calls) == 1 else json.dumps(plan())

    _, report = asyncio.run(organize_outline(sample(), call))
    assert report["status"] == "organized"
    assert len(calls) == 3
    assert "Fix this validation error" in calls[1]


def test_failed_global_organization_retains_all_content():
    async def call(*args, **kwargs):
        return '{"groups": []}'

    result, report = asyncio.run(organize_outline(sample(), call))
    assert result == sample()
    assert report["status"] == "fallback"


def test_short_coherent_outline_needs_no_extra_call():
    async def call(*args, **kwargs):
        raise AssertionError("unnecessary model call")

    result, report = asyncio.run(organize_outline("- 开场论点\n  - 正文论证", call))
    assert report["status"] == "already_compact"
    assert result == "- 开场论点\n  - 正文论证"


def test_heading_article_outlines_keep_three_levels():
    assert outline_blocks("## 论点\n### 依据\n#### 限制\n## 结论") == [
        "- 论点\n  - 依据\n    - 限制",
        "- 结论",
    ]


def flat_sample(count):
    return "\n".join(
        f"- 第{i}条事实 [00:{i // 60:02}:{i % 60:02}]" for i in range(count)
    )


def test_independent_entries_keep_source_order_without_inventing_semantic_links():
    calls = []

    async def call(prompt, **kwargs):
        calls.append(prompt)
        return '{"groups":[]}'

    source = flat_sample(12)
    result, report = asyncio.run(organize_outline(source, call))
    assert len(calls) == 1
    assert report["status"] == "independent" and report["range_navigation"]
    assert len(outline_blocks(result)) == 3
    assert [
        line[2:] for line in result.splitlines() if line.startswith("  ")
    ] == source.splitlines()
    assert "→" in result
    assert asyncio.run(organize_outline(result, call))[0] == result
    assert len(calls) == 1


@pytest.mark.parametrize("count", [4, 6, 9, 10])
def test_small_flat_outline_is_grouped_once(count):
    calls = []

    async def call(prompt, **kwargs):
        calls.append(prompt)
        return json.dumps({"groups": [
            {"title": "背景", "first": 1, "last": 2},
            {"title": "解决办法", "first": 3, "last": count},
        ]})

    source = flat_sample(count)
    result, report = asyncio.run(organize_outline(source, call))
    assert len(calls) == 1
    assert report["status"] == "organized"
    assert not report["reviewed"]
    assert [
        line[2:] for line in result.splitlines() if line.startswith("  ")
    ] == source.splitlines()
    assert asyncio.run(organize_outline(result, call))[0] == result
    assert len(calls) == 1


@pytest.mark.parametrize("count,budget", [(4, 9000), (9, 9000), (11, 512), (125, 512)])
def test_bad_response_or_tiny_context_keeps_order_and_adds_navigation(count, budget):
    async def call(*args, **kwargs):
        return json.dumps({"groups": [
            {"title": f"主题{i}", "first": i, "last": i} for i in range(1, count + 1)
        ]})

    source = flat_sample(count)
    result, report = asyncio.run(organize_outline(source, call, budget=budget))
    assert report["status"] == "fallback" and report["range_navigation"]
    assert 2 <= len(outline_blocks(result)) <= 10
    leaves = [line.strip() for line in result.splitlines() if "[00:" in line]
    assert leaves == source.splitlines()
    assert not any("[00:" in block.splitlines()[0] for block in outline_blocks(result))


def test_bad_review_preserves_the_valid_plan():
    async def call(prompt, **kwargs):
        if "Review this draft" in prompt:
            return '{"groups":[]}'
        return json.dumps(plan())

    result, report = asyncio.run(organize_outline(flat_sample(12), call))
    assert len(outline_blocks(result)) == 2
    assert report["status"] == "organized" and not report["reviewed"]


def test_short_topic_extraction_avoids_an_extra_request(monkeypatch):
    from app.services.analysis.grounded_outline import TOPICAL_OUTLINE_SCHEMA
    from app.services.analysis.llm import LLMService

    calls = []

    async def call(prompt, *, system_prompt, response_schema, **kwargs):
        calls.append(prompt)
        assert response_schema == TOPICAL_OUTLINE_SCHEMA
        assert "topic" in system_prompt
        return json.dumps({"points": [
            {"topic": topic, "title": f"事实{i}", "quote": f"原文{i}", "evidence_ids": [i]}
            for i, topic in enumerate(["起因", "起因", "措施", "措施", "起因", "起因"], 1)
        ]})

    svc = LLMService()
    monkeypatch.setattr(svc, "_call", call)
    srt = "\n\n".join(
        f"{i}\n00:00:0{i},000 --> 00:00:0{i},500\n原文{i}" for i in range(1, 7)
    )
    result = asyncio.run(svc.mindmap(srt))
    tree = mindmap_markdown_to_timed_tree(result)
    assert len(calls) == 1
    assert [group["title"] for group in tree["children"]] == ["起因", "措施", "起因"]
    assert [line.strip() for line in result.splitlines() if line.startswith("  ")] == [
        f"- 事实{i} [00:00:0{i},000 - 00:00:0{i},500]" for i in range(1, 7)
    ]
