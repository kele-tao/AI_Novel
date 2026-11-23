"""
Prompt registry: single home for every template + its schema version.

Templates are deliberately compact: user data is injected as structured blocks
so a long novel never degenerates into "head + tail" truncation.
"""
from __future__ import annotations

PROMPT_VERSION = "2025.11"

SYSTEM_WRITER = (
    "你是资深中文小说家与结构编辑。你的写作必须严格服从给定的故事圣经与规划，"
    "不得擅自更改人物姓名、身份、既有设定与已发生事件。只输出要求的正文或 JSON。"
)
SYSTEM_PLANNER = (
    "你是长篇小说结构策划。你必须把上一层的规划当作硬约束，只做细化不做推翻；"
    "只输出符合 schema 的 JSON，不要任何解释性文字。"
)
SYSTEM_REVIEWER = (
    "你是苛刻的一致性审校编辑。你只依据给定的故事圣经与正文找问题，"
    "问题必须可定位、可修改；只输出符合 schema 的 JSON。"
)
SYSTEM_EXTRACTOR = (
    "你是设定抽取器。你只从给定正文中抽取客观发生的设定变化，"
    "不臆造、不推测；只输出符合 schema 的 JSON。"
)

# ---------------------------------------------------------------- outline ----
OUTLINE_TEMPLATE = """请为下面这个题材写一份可执行的长篇小说总纲。

题材：{topic}
计划章节数：{chapters}
题材模板：{template}

要求：
1. 第一行输出「标题：<书名>」。
2. 给出全书总纲：核心冲突、主角与对手的目标、三幕结构、结局走向。
3. 按章列出章节标题（只写标题，不写正文），章数与计划一致。
4. 列出 6-10 条关键伏笔，每条写明计划回收的位置。
5. 不要出现任何与题材无关的模板化套话。
"""

BOOK_PLAN_TEMPLATE = """请为《{title}》生成全书总纲的结构化规划。

题材：{topic}
全书大纲：
{outline}

已生成的整体走向与既有章节：
{history}

请输出 JSON，字段：logline, theme, premise, protagonist_arc, antagonist_arc,
structure（数组，元素含 act/chapters/goal）, volumes（数组，元素含 seq/title/intent/arc/climax）,
foreshadows（数组，元素含 code/title/description/planned_payoff_chapter_seq）,
world_rules（字符串数组）。

硬约束：
- 庙算与既有章节不冲突；已有事件不得被改写；
- volumes 的章节区间必须覆盖全书；
- 伏笔编号从 FS-01 开始连续。
"""

VOLUME_PLAN_TEMPLATE = """请细化第 {volume_seq} 卷的规划。

书名：{title}
全书总纲：
{book_digest}

本卷既有设定：{volume_existing}
本卷需要覆盖的章节：第 {start_seq} 章 ～ 第 {end_seq} 章（共 {chapter_count} 章）
故事圣经切片：
{bible_slice}

请输出 JSON，字段：title, intent, arc, climax, chapters
（数组，元素含 seq/title/outline/goal）。

硬约束：章节 seq 必须与上表一一对应；不得引入与圣经矛盾的设定。
"""

CHAPTER_PLAN_TEMPLATE = """请为第 {seq} 章写一份可以直接执行的大纲与节拍。

书名：{title}　卷：{volume_title}
全书总纲：{book_digest}
本卷规划：{volume_digest}
前情（最近章摘要 + 关键片段）：
{recent}

本章需要推进的内容：{chapter_outline}

故事圣经切片：
{bible_slice}

请输出 JSON，字段：title, outline, pov, goal, conflict, turning_point,
ending_hook, beats（数组，元素含 seq/kind/summary/goal/entities/must_include）,
foreshadow_plant（编号数组）, foreshadow_payoff（编号数组）, target_words。

要求：4-6 个节拍；每个节拍必须推进冲突；章末留钩子。
"""

PROSE_TEMPLATE = """请写第 {seq} 章《{title}》的正文。

全书总纲：{book_digest}
本卷定位：{volume_digest}
本章大纲与节拍：
{chapter_plan}

故事圣经（必须严格遵守）：
{bible_slice}

最近章节全文（用于保持语感与衔接）：
{recent_full}

关键片段检索（与本章相关的历史正文）：
{retrieval}

写作要求：
- 目标字数约 {word_count} 字；
- 第三人称限知视角，视角人物：{pov}；
- 必须按节拍推进，不得跳过转折点；
- 人物姓名、身份、称谓、既有设定必须与故事圣经完全一致；
- 只输出正文，不要输出标题层级、说明或评论。
"""

REVIEW_TEMPLATE = """请审校下面这段正文与故事圣经的一致性。

故事圣经：
{bible_slice}

本章规划：
{chapter_plan}

正文：
{content}

请输出 JSON，字段：scores（对象，含 consistency/style/pacing/character_voice，0-100）,
summary（字符串）, issues（数组，元素含 category/severity/description/quote/suggestion/
foreshadow_codes）。

规则：
- category 取值：consistency / foreshadow / style / pacing / character；
- severity 取值：blocker / major / minor；
- 每个问题必须能从正文中引用原文（quote 字段）；
- 没有问题就返回空数组，不要编造。
"""

SUMMARY_TEMPLATE = """请用 120-200 字概括下面这一章发生了什么，保留人物、地点、关键物件与转折，不评价。

章节：{chapter_title}
正文：
{content}
"""

BIBLE_EXTRACT_TEMPLATE = """请从下面这段正文中抽取故事圣经的结构化变更。

既有实体（避免重复创建）：
{existing_entities}

本章之前的关键设定摘要：
{bible_slice}

正文：
{content}

请输出 JSON，字段：
- entities：数组，元素含 entity_type(character/location/item/org/rule/concept)、
  name、aliases、summary、attributes、importance(major/minor)；
- states：数组，元素含 entity_name、state、delta；
- relations：数组，元素含 from、to、relation_type、description；
- timeline：数组，元素含 title、story_time、description、location、participants；
- foreshadows：数组，元素含 code、title、description、status、plant_chapter_seq、
  planned_payoff_chapter_seq。

硬约束：只记录正文里明确发生的事；没有变化就给空数组。
"""

REWRITE_TEMPLATE = """请按要求改写下面这段小说正文。

改写要求：{instruction}
故事圣经约束：
{bible_slice}

原文：
{text}

只输出改写后的正文，保持与上下文的衔接，不要解释。
"""


def render(template: str, **kwargs) -> str:
    """Safe format: unknown placeholders are left untouched rather than raising."""
    class _Safe(dict):
        def __missing__(self, key):  # pragma: no cover - trivial
            return "{" + key + "}"

    return template.format_map(_Safe(**kwargs))
