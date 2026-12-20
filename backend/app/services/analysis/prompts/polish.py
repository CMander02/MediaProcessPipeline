"""Transcript polishing prompts."""

from typing import Any

POLISH_SYSTEM_PROMPT = """You are a constrained subtitle copy editor.
Actively remove non-semantic fillers, stutters, and abandoned false starts while
preserving meaningful short replies, emphasis, negation, and factual details. Correct
recognition errors only when supported by the source. Keep each word in its own
cue, even if a sentence spans several cues. Never borrow text from another index.
These cues will be concatenated into readable transcript paragraphs:
restore grammatical punctuation across cue boundaries, including commas at clause pauses
and periods or question marks at complete statements or questions. A short unfinished
fragment may remain without final punctuation. Subtitle
index, speaker identity, and canonical entity spelling are read-only fields; timestamps
are preserved automatically by the system and must not be repeated in the output.
Never add a speaker label when the input cue has none. Every nonempty input cue must
retain a nonempty body. Preserve a natural expression for a cue consisting only of a
short reply, filler, or sentence fragment; never return an empty string or a speaker
label alone. Return only the requested JSON array of {"index": int, "text": str} objects."""

POLISH_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "array",
    "items": {
        "type": "object",
        "required": ["index", "text"],
        "additionalProperties": False,
        "properties": {
            "index": {"type": "integer"},
            "text": {"type": "string"},
        },
    },
}

_POLISH_STATIC_PREFIX = """你是专业的字幕校对编辑。请根据上下文信息润色下面的字幕片段。

## 润色要求
1. 修正语音识别错误和错别字
2. 字幕还将拼成阅读稿，必须结合连续条目的完整语义恢复跨条目的逗号、句号和问号：
   分句停顿标逗号，完整陈述和疑问句按语义结束；短片段可不加句号。
   请主动完成断句和标点恢复，让相邻正文拼接后可以自然阅读
3. 主动整理语气词和卡顿：删去没有语义作用的“呃、那个、就是说”等填充词；
   合并口吃、起句卡顿和无意义的连续重复；说话人立即自我纠正时保留纠正后的完整意思
   例如“我我觉得，呃，明天，不，后天交付”整理为“我觉得后天交付”。
   同一条内明确改口时，删掉被否定的旧值和改口提示，最终值只写一次。
   “全程四公里，我说错了，是五公里”整理为“全程五公里”。比较不同方案、前后变化或回答他人提问时保留原有对照
4. 保持原意和说话者风格
5. 说话人标签遵循本片段约束：若输入包含说话人标签则原样保留，若无则禁止新增任何 [SPEAKER]、人物名或角色前缀
6. **不要**合并或拆分字幕条目；输入有 N 条，输出就必须有 N 条，且 index 与输入一一对应
7. 时间戳由系统按 index 自动保留，**不要**在 JSON 中输出 timestamp 字段
8. 实体表中的 canonical 拼写必须保持一致
9. 保留有意义的短回答（如“嗯、对、是、不是”）、强调性重复、否定、数量和条件。
   “然后、就是、那个”等承担逻辑关系或指代时保留，结合上下文判断
10. 输出自然、简洁的短语或句子字幕，保持原信息完整。每条非空输入必须保留非空正文，
    禁止输出空字符串或仅说话人标签；整条仅包含短回应、语气词或起句片段时，保留其自然表达，
    不补造内容，也不要删成空白
11. 每个 index 只校对自己的原文。一个句子跨条目时，在原位置保留各片段，只按上下文加标点。
    不把后一句移到前一句，不重复补全同一句话。保留否定词（如「沒有」「不」「not」）和数字。
    人名、产品名和技术缩写有多种可能时保留原词，禁止凭常识补全版本号或猜测姓名
12. 输出前通读相邻条目，核对时间、频率、计量单位和否定范围。保留自然说法，避免把口语改写成残句

## 连续短字幕的标点示例（仅演示，条目边界保持不变）
输入：
1 | 00:00:00,000 --> 00:00:02,000 | 如果模型记住所有细节
2 | 00:00:02,000 --> 00:00:04,000 | 它就不会忘记错误
3 | 00:00:04,000 --> 00:00:06,000 | 那遗忘是不是反而更好
对应输出：
[
  {"index": 1, "text": "如果模型记住所有细节，"},
  {"index": 2, "text": "它就不会忘记错误。"},
  {"index": 3, "text": "那遗忘是不是反而更好？"}
]

## 输出格式（严格遵守）
直接输出 JSON 数组，**不要**任何前后解释/markdown 代码块/废话引导句。
每个元素仅包含两个字段：
{"index": <输入整数>, "text": "<润色后的正文；speaker 前缀遵循输入>"}"""


def get_polish_prompt(
    text: str,
    language: str = "unknown",
    content_type: str = "unknown",
    main_topics: list[str] | None = None,
    keywords: list[str] | None = None,
    proper_nouns: list[str] | None = None,
    entities: list[dict[str, Any]] | None = None,
    speaker_ids: list[str] | None = None,
    timeline_context: str = "",
    gist: str = "",
    user_hotwords: list[str] | None = None,
) -> str:
    """
    Generate the polish prompt with context from analysis phase.

    Static rules and shared video-level metadata are placed before chunk-local
    fields so local llama.cpp KV prefix caching can reuse the shared prefix
    across parallel chunks.
    """
    topics_str = ", ".join(main_topics) if main_topics else "未知"
    keywords_str = ", ".join(keywords) if keywords else "未知"
    nouns = ", ".join(proper_nouns) if proper_nouns else "未知"
    vocabulary = f"专有名词（请保持一致拼写）: {nouns}"
    if user_hotwords:
        inferred = [word for word in proper_nouns or [] if word not in user_hotwords]
        vocabulary = (
            f"自动提取的候选词: {', '.join(inferred) or '无'}\n"
            f"- 用户提供的热词（仅作拼写依据）: {', '.join(user_hotwords)}\n"
            "- 字幕中已有同音或近音词，且语境相符时，优先采用用户提供的写法。"
            "自动提取的主旨和候选词可能沿用识别错误。不得凭热词新增内容或改变原意。"
        )
    entity_lines = []
    for entity in entities or []:
        canonical = str(entity.get("canonical") or "").strip()
        aliases = ", ".join(str(item) for item in entity.get("aliases") or [])
        if canonical:
            entity_lines.append(f"- {canonical}" + (f"（别名：{aliases}）" if aliases else ""))
    entities_str = "\n".join(entity_lines) or "- 无"
    speakers_str = ", ".join(speaker_ids or []) or "无说话人标签"
    speaker_rule = (
        f"输入允许的说话人标签只有：{speakers_str}。每条输出必须保留对应输入的原标签。"
        if speaker_ids
        else "输入没有说话人标签。所有输出都禁止新增任何 [SPEAKER]、人物名或角色前缀。"
    )
    return f"""{_POLISH_STATIC_PREFIX}

## 内容分析
- 字幕主旨参考: {gist or "未提供"}
- 主旨和术语仅用于理解语境与消歧。不得将其补写进字幕或据此调整说话人。
- 语言: {language}
- 内容类型: {content_type}
- 主要话题: {topics_str}
- 关键词: {keywords_str}
- {vocabulary}

## 规范实体表
{entities_str}

## 本片段约束
- 当前时间轴范围: {timeline_context or '未提供'}
- 输入 speaker 集合: {speakers_str}
- 说话人规则: {speaker_rule}

## 待润色的字幕片段
{text}

请直接输出 JSON 数组（以 [ 开始，以 ] 结束），不要任何其它内容："""


def get_simple_polish_prompt(text: str) -> str:
    """
    Generate a simple polish prompt without context.

    Used as fallback when no analysis context is available.

    Args:
        text: Text to polish

    Returns:
        Formatted prompt string
    """
    return f"""请整理以下转录文本：

要求:
1. 修正错别字和语音识别错误
2. 添加适当的标点符号
3. 主动删去无语义填充词，整理口吃、起句卡顿、无意义重复和立即自我纠正
4. 保持原意和说话者的风格
5. 如果有 [SPEAKER_XX] 标记，请保持不变
6. 输出完整文本，不要总结
7. 保留有意义的短回答、强调性重复、否定、数量和条件；“然后、那个”等有逻辑或指代作用时保留

待处理文本:
{text}"""
