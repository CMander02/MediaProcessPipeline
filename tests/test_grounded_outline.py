import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.services.analysis.grounded_outline import grounded_chapter_outline


@pytest.mark.asyncio
async def test_short_map_allows_several_facts_per_topic_without_losing_the_last_one():
    calls = []
    source = "\n\n".join(f"第{i}项有依据的事实。" for i in range(1, 16))

    async def call(prompt, **kwargs):
        calls.append(prompt)
        return {"points": [
            {"topic": f"主题{(i-1)//3}", "title": f"第{i}项事实", "quote": f"第{i}项",
             "evidence_ids": [i]} for i in range(1, 16)
        ]}

    result = await grounded_chapter_outline("测试", source, call, topics=True)
    assert len(calls) == 1
    assert result.count("  - ") == 15
    assert result.endswith("  - 第15项事实")


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [13, 26])
async def test_dense_chapter_keeps_verified_points_even_if_json_mode_overshoots(count):
    calls = []
    text = "\n\n".join(f"设施{i}已在本月完成检修。" for i in range(1, count + 1))

    async def call(prompt, **kwargs):
        calls.append(prompt)
        return {"points": [
            {"title": f"检修设施{i}", "quote": f"设施{i}已在本月完成检修", "evidence_ids": [i]}
            for i in range(1, count + 1)
        ]}

    result = await grounded_chapter_outline("设施检修", text, call)
    assert len(calls) == 1
    assert len(result.splitlines()) == count
    assert result.endswith(f"- 检修设施{count}")


@pytest.mark.asyncio
@pytest.mark.parametrize("topics", [True, False])
async def test_a_prefix_only_response_gets_one_repair_then_includes_source_tail(topics):
    calls = []
    text = "\n\n".join(
        f"第{i}个问题的解决步骤和具体责任人需要在明天的例会上一并公布。"
        for i in range(1, 13)
    )

    async def call(prompt, **kwargs):
        calls.append(prompt)
        return {"points": [
            {"topic": "开场", "title": f"讨论第{i}个问题", "quote": f"第{i}个问题",
             "evidence_ids": [i]} for i in range(1, 4)
        ]}

    result = await grounded_chapter_outline("测试", text, call, topics=topics)
    assert len(calls) == 2 and "遗漏" in calls[1]
    assert "第12个问题" in result
    assert "讨论第1个问题" in result


@pytest.mark.asyncio
@pytest.mark.parametrize("variant", ["ok", "outside", "timeout", "silent", "no_questions"])
async def test_missing_interview_passage_is_rechecked_without_rewriting_its_neighbors(variant):
    source = []
    for i in range(1, 25):
        body = f"第{i}项的调整结果仍需在下个月核验。"
        if i in (9, 13) and variant != "no_questions":
            body = "这项调整对实际使用者有什么影响？"
        start = (i - 1) * 6
        end = start + (1 if variant == "silent" else 5)
        source.append(
            f"[00:{start // 60:02d}:{start % 60:02d},000 --> "
            f"00:{end // 60:02d}:{end % 60:02d},000] {body}"
        )
    calls = []

    async def call(prompt, **kwargs):
        calls.append(prompt)
        if len(calls) == 1:
            return {"points": [
                {"title": "第一部分", "quote": "第1项的调整", "evidence_ids": [1, 8]},
                {"title": "最后部分", "quote": "第24项的调整", "evidence_ids": [17, 24]},
            ]}
        assert len(calls) == 2
        if variant == "timeout":
            raise TimeoutError()
        return {"points": [{
            "title": "中间的核验事项", "quote": "第10项的调整",
            "evidence_ids": [1, 10] if variant == "outside" else [10],
        }]}

    result = await grounded_chapter_outline("访谈", "\n".join(source), call)
    assert len(calls) == (1 if variant in {"silent", "no_questions"} else 2)
    if len(calls) > 1:
        assert "SOURCE 9 " in calls[1] and "SOURCE 16 " in calls[1]
        assert "SOURCE 8 " not in calls[1] and "SOURCE 17 " not in calls[1]
    assert "第一部分" in result and "最后部分" in result
    if variant == "ok":
        assert result.index("第一部分") < result.index("中间的核验事项") < result.index("最后部分")
        assert "00:00:54,000 - 00:00:59,000" in result
    else:
        assert "中间的核验事项" not in result


@pytest.mark.asyncio
async def test_a_late_result_citing_the_introduction_stays_with_its_quoted_topic():
    source = "\n\n".join(
        f"{i}\n00:00:0{i},000 --> 00:00:0{i},800\n{text}"
        for i, text in enumerate(
            ("东区两栋楼", "另有对照楼", "现在看计量结果", "用量降了", "百分之十"), 1
        )
    )

    async def call(prompt, **kwargs):
        return {"points": [
            {"title": "东区范围", "topic": "对象", "evidence_ids": [1], "quote": "东区两栋楼"},
            {"title": "有对照", "topic": "对象", "evidence_ids": [2], "quote": "对照楼"},
            {"title": "说明结果", "topic": "成效", "evidence_ids": [3], "quote": "计量结果"},
            {"title": "东区用量降了百分之十", "topic": "成效", "evidence_ids": [1, 4, 5],
             "quote": "用量降了百分之十"},
        ]}

    result = await grounded_chapter_outline("范围和计量", source, call, topics=True)
    assert [line for line in result.splitlines() if line.startswith("- ")] == ["- 对象", "- 成效"]
    assert result.endswith("东区用量降了百分之十 [00:00:04,000 - 00:00:05,800]")


@pytest.mark.asyncio
async def test_identical_quotes_do_not_bridge_distant_turns():
    async def call(prompt, **kwargs):
        return {"points": [
            {"title": title, "quote": "对。", "evidence_ids": [i]}
            for i, title in enumerate(["确认开始", "确认结束"], 1)
        ]}

    source = "1\n00:00:01,000 --> 00:00:02,000\n对。\n\n2\n00:03:00,000 --> 00:03:01,000\n对。"
    result = await grounded_chapter_outline("测试", source, call)
    assert "确认开始 [00:00:01,000 - 00:00:02,000]" in result
    assert "确认结束 [00:03:00,000 - 00:03:01,000]" in result
from app.services.analysis.long_text import byte_size


@pytest.mark.asyncio
async def test_large_provider_context_still_reviews_later_chapter_windows():
    import re

    seen_ids = []
    prompts = []
    async def call(prompt, *, system_prompt):
        prompts.append(prompt)
        rows = re.findall(r"^SOURCE (\d+): (.+)$", prompt, re.MULTILINE)
        seen_ids.extend(int(identifier) for identifier, _ in rows)
        identifier, text = rows[-1]
        return json.dumps({"points": [{"title": text[:25],
            "evidence_ids": [int(identifier)], "quote": text[:25]}]}, ensure_ascii=False)

    source = "\n\n".join(f"讨论问题{i}：" + "解释这个问题的条件与依据。" * 15 for i in range(100))
    await grounded_chapter_outline("较长的单一来源章节", source, call, budget=100000)
    assert len(prompts) >= 3
    assert all(byte_size(prompt) <= 12000 for prompt in prompts)
    assert seen_ids == list(range(1, 101))


@pytest.mark.asyncio
async def test_timed_outline_uses_source_ids_for_programmatic_time_ranges():
    prompts = []

    async def call(prompt, *, system_prompt):
        prompts.append((prompt, system_prompt))
        return json.dumps(
            {
                "points": [
                    {
                        "title": "嘉宾在给定条件下保留人工判断",
                        "evidence_ids": [1, 3],
                        "quote": "人工判断仍然重要",
                    }
                ]
            },
            ensure_ascii=False,
        )

    result = await grounded_chapter_outline(
        "短章节",
        "[00:00:01,000 --> 00:00:02,000] [徐天音] 嘉宾认为工具可以自动测量。\n"
        "[00:00:03,000 --> 00:00:04,000] 但条件和风险需要解释。\n"
        "[00:00:05,000 --> 00:00:06,000] 人工判断仍然重要",
        call,
    )

    assert result == "- 嘉宾在给定条件下保留人工判断 [00:00:01,000 - 00:00:06,000]"
    assert "全局时间轴" in prompts[0][0]
    assert "SOURCE 1" in prompts[0][0] and "SOURCE 3" in prompts[0][0]
    assert "source IDs" in prompts[0][1]


@pytest.mark.asyncio
async def test_plain_article_never_invents_timestamps():
    async def call(prompt, *, system_prompt):
        return json.dumps(
            {
                "points": [
                    {
                        "title": "摘要保留政策条件",
                        "evidence_ids": [2],
                        "quote": "政策必须根据证据调整",
                    }
                ]
            },
            ensure_ascii=False,
        )

    result = await grounded_chapter_outline(
        "文章章节",
        "摘要提出核心问题。\n\n政策必须根据证据调整。",
        call,
    )
    assert result == "- 摘要保留政策条件"
    assert "[" not in result


@pytest.mark.asyncio
async def test_bad_quote_gets_one_evidence_repair():
    calls = []

    async def call(prompt, *, system_prompt):
        calls.append(prompt)
        if len(calls) == 1:
            return (
                '{"points":[{"title":"未经支持的结论",'
                '"evidence_ids":[1],"quote":"模型猜到的句子"}]}'
            )
        return '{"points":[{"title":"可核对的结论","evidence_ids":[1],"quote":"原文事实"}]}'

    result = await grounded_chapter_outline("章节", "原文事实", call)
    assert result == "- 可核对的结论"
    assert len(calls) == 2
    assert "未通过验证" in calls[1]
    assert "point[0]" in calls[1]
    assert "source IDs" in calls[1]


@pytest.mark.asyncio
async def test_second_invalid_response_falls_back_to_source_excerpt():
    calls = []

    async def call(prompt, *, system_prompt):
        calls.append(prompt)
        return '{"points":[{"title":"幻觉","evidence_ids":[1],"quote":"不存在"}]}'

    result = await grounded_chapter_outline("章节", "只有原文", call)
    assert result == "- 原文片段：只有原文"
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_repair_keeps_valid_points_and_replaces_only_invalid_point():
    calls = []

    async def call(prompt, *, system_prompt):
        calls.append(prompt)
        return json.dumps(
            {
                "points": [
                    {"title": "有效事实", "evidence_ids": [1], "quote": "原文事实"},
                    {"title": "无效事实", "evidence_ids": [2], "quote": "模型杜撰"},
                ]
            },
            ensure_ascii=False,
        )

    result = await grounded_chapter_outline("章节", "原文事实\n\n第二段原文", call)
    assert calls and len(calls) == 2
    assert "- 有效事实" in result
    assert "- 原文片段：第二段原文" in result
    assert result.count("- ") == 2


@pytest.mark.asyncio
async def test_short_chapter_can_return_zero_points():
    async def call(prompt, *, system_prompt):
        return '{"points":[]}'

    assert await grounded_chapter_outline("片头", "一句很短的话", call) == ""


@pytest.mark.asyncio
async def test_long_plain_paragraph_keeps_tail_and_respects_budget():
    prompts = []

    async def call(prompt, *, system_prompt):
        prompts.append(prompt)
        return '{"points":[]}'

    text = "一段很长的正文。" * 700 + " TAIL_MARKER"
    await grounded_chapter_outline("长文章", text, call, budget=900)
    assert len(prompts) > 1
    assert any("TAIL_MARKER" in prompt for prompt in prompts)
    assert all(byte_size(prompt) <= 900 for prompt in prompts)


@pytest.mark.asyncio
async def test_duplicate_same_segment_points_are_merged():
    async def call(prompt, *, system_prompt):
        return json.dumps(
            {
                "points": [
                    {"title": "同一事实", "evidence_ids": [1], "quote": "同一句事实"},
                    {"title": "同一事实", "evidence_ids": [1], "quote": "同一句事实"},
                ]
            },
            ensure_ascii=False,
        )

    result = await grounded_chapter_outline("章节", "同一句事实", call)
    assert result == "- 同一事实"


@pytest.mark.asyncio
async def test_quote_can_span_adjacent_cues_without_speaker_prefixes():
    async def call(prompt, *, system_prompt):
        return json.dumps(
            {
                "points": [
                    {
                        "title": "跨 cue 的连续事实",
                        "evidence_ids": [1, 2],
                        "quote": "第一句第二句",
                    }
                ]
            },
            ensure_ascii=False,
        )

    result = await grounded_chapter_outline(
        "章节",
        "[00:00:01,000 --> 00:00:02,000] [甲] 第一句\n"
        "[00:00:02,000 --> 00:00:03,000] [乙] 第二句",
        call,
    )
    assert result == "- 跨 cue 的连续事实 [00:00:01,000 - 00:00:03,000]"
