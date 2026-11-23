"""
Deterministic local "LLM".

The whole product must be demoable with zero API keys (ai-docs 需求 P0 acceptance),
so every purpose has a believable local generator: outlines, layered plans,
chapter prose, reviews, summaries and bible extraction.  Output is seeded by the
prompt digest, so a given chapter always produces the same draft — important for
tests and for "regenerate gives me the same story" demos.

Mock context hints are passed via LLMRequest.context:
    {"kind": "outline"|"plan_book"|"plan_volume"|"plan_chapter"|"prose"|
             "review"|"summary"|"bible"|"rewrite",
     "chapter_title": ..., "seq": ..., "word_count": ..., "beats": [...],
     "characters": [...], "places": [...], "topic": ..., "outline": ...}
"""
from __future__ import annotations

import hashlib
import json
import random
import re
import time
from typing import Iterator

from .base import BaseProvider

_SENTENCES = [
    "窗外的雨下得没有尽头，像有人在屋檐上慢慢地数着时间。",
    "他没有回头，只是把手里的东西又握紧了一分。",
    "空气里有旧木头和铁锈混合的味道，让人想起某个不该想起的下午。",
    "她听见自己的心跳，一下一下，敲在这间过于安静的屋子里。",
    "远处传来一声钝响，随即又被更深的寂静吞没。",
    "炉火把两个人的影子投在墙上，一长一短，像在争执。",
    "他忽然意识到，有些话说出口之后，就再也不能收回。",
    "风从门缝里挤进来，带着潮气，也带着某种迟到的消息。",
    "她低头看着桌面上的纹路，那些纹路像极了她走过的路。",
    "没有人开口，沉默本身成了第三个人，坐在他们中间。",
]

_DIALOGUE = [
    "「你真的想清楚了吗？」{name}的声音很轻，却像钉子一样钉在原地。",
    "「我没有别的选择。」他说，眼睛盯着门外的黑暗，「从来都没有。」",
    "「如果这次还是错了呢？」她问。",
    "「那就错到底。」{name}笑了一下，那笑意没有抵达眼睛。",
    "「你欠我的，不是一句对不起。」她说完，转身推开门。",
    "「你以为你在救我，」{name}说，「其实你只是在救你自己。」",
]

_ACTIONS = [
    "{name}把外套挂在门后，动作比平时慢了半拍。",
    "{name}绕过桌角，指尖在桌面上轻轻一叩，像在确认什么。",
    "他/她把那张纸折好，塞回内袋，那里已经放了三样东西。",
    "{name}停顿了一瞬，然后继续往前走，脚步声在走廊里被无限拉长。",
    "她数着台阶往上走，走到第十七级时，忽然停住。",
]

_TRANSITIONS = [
    "夜色更深了。",
    "时间在这里变得黏稠。",
    "事情就是从这里开始偏离轨道的。",
    "后来的很多年里，他都会反复想起这一刻。",
    "没有人知道，这个决定会把他们带向哪里。",
]

_PLACES = ["旧宅的回廊", "码头边的仓库", "城北的电车站", "雨后的石桥", "亮着灯的茶室", "废弃的钟楼"]
_OBJECTS = ["一枚生了锈的钥匙", "半张被撕开的地图", "一本没有书名的册子", "一只停摆的怀表", "一封未寄出的信"]
_EMOTIONS = ["克制的愤怒", "迟来的悔意", "几乎察觉不到的恐惧", "被压住的期待"]


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class MockProvider(BaseProvider):
    kind = "mock"

    # ------------------------------------------------------------------ api
    def complete(self, messages, *, max_tokens, temperature, json_mode=False, timeout=None):
        prompt = "\n".join(str(m.get("content", "")) for m in messages)
        ctx = {}
        marker = re.search(r"<<MOCK_CTX:(\{.*?\})>>", prompt, re.S)
        if marker:
            try:
                ctx = json.loads(marker.group(1))
            except json.JSONDecodeError:
                ctx = {}
        kind = ctx.get("kind") or ("json" if json_mode else "prose")
        text = self._render(kind, ctx, prompt, max_tokens)
        prompt_tokens = max(1, len(prompt) // 3)
        completion_tokens = max(1, len(text) // 2)
        usage = {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
            "estimated": True,
        }
        return text, usage

    def stream(self, messages, *, max_tokens, temperature, json_mode=False, timeout=None) -> Iterator[str]:
        text, _usage = self.complete(messages, max_tokens=max_tokens, temperature=temperature,
                                     json_mode=json_mode, timeout=timeout)
        step = 24
        for idx in range(0, len(text), step):
            yield text[idx:idx + step]
            time.sleep(0.004)

    # ------------------------------------------------------------- renderers
    def _render(self, kind: str, ctx: dict, prompt: str, max_tokens: int) -> str:
        rnd = random.Random(_digest(prompt + kind))
        if kind == "outline":
            return self._outline(ctx, rnd)
        if kind == "plan_book":
            return self._plan_book(ctx, rnd)
        if kind == "plan_volume":
            return self._plan_volume(ctx, rnd)
        if kind == "plan_chapter":
            return self._plan_chapter(ctx, rnd)
        if kind == "review":
            return self._review(ctx, rnd)
        if kind == "summary":
            return self._summary(ctx, rnd)
        if kind == "bible":
            return self._bible(ctx, rnd)
        if kind == "rewrite":
            return self._rewrite(ctx, rnd)
        return self._prose(ctx, rnd)

    # -------------------------------------------------------------- content
    def _names(self, ctx: dict) -> list[str]:
        names = [n for n in (ctx.get("characters") or []) if n]
        return names or ["沈砚", "陆知微", "老周"]

    def _outline(self, ctx: dict, rnd: random.Random) -> str:
        topic = ctx.get("topic") or "一个关于时间与选择的故事"
        chapters = int(ctx.get("chapters") or 12)
        names = self._names(ctx)
        lines = ["标题：" + (ctx.get("title") or topic[:18]), "", "## 全书总纲", ""]
        lines.append(
            "故事围绕「" + topic + "」展开。主线是被日常生活压住的人，在一次意外中被推到选择的悬崖边；"
            "支线是" + names[0] + "与" + (names[1] if len(names) > 1 else "旧友") + "之间那笔算不清的旧账。"
            "全书分三幕：把秩序打碎、在废墟里辨认彼此、以代价换取一次真实的决定。"
        )
        lines.append("")
        lines.append("## 分章")
        for seq in range(1, chapters + 1):
            lines.append(str(seq) + ". 第" + str(seq) + "章 " + self._chapter_title(seq, topic, rnd))
        lines.append("")
        lines.append("## 关键伏笔")
        lines.append("1. " + rnd.choice(_OBJECTS) + "在第一幕被随手放下，第三幕成为唯一的凭据")
        lines.append("2. " + names[0] + "习惯性的一句口头禅，在终章被另一个人原样说出")
        lines.append("3. 钟楼的时间被人为拨慢过七分钟")
        return "\n".join(lines)

    def _chapter_title(self, seq: int, topic: str, rnd: random.Random) -> str:
        pool = ["雨夜来客", "旧账", "回声", "第七分钟", "无人应答", "空房间", "借来的名字",
                "迟到的信", "对面的灯", "一次交易", "裂缝", "把话说完", "最后一班车"]
        return pool[(seq - 1) % len(pool)]

    def _plan_book(self, ctx: dict, rnd: random.Random) -> str:
        topic = ctx.get("topic") or "一个关于时间与选择的故事"
        names = self._names(ctx)
        payload = {
            "logline": topic,
            "theme": "人如何在不体面的处境里，仍然做出一次体面的选择",
            "premise": "一次被误认为偶然的相遇，把三个人各自掩埋的旧事重新翻了出来。",
            "protagonist_arc": names[0] + "从回避到直面：不再用忙碌换取平静，而是承认自己当年的缺席。",
            "antagonist_arc": (names[1] if len(names) > 1 else "对手") + "从掌控到失控：越是想把一切按回原位，越暴露自己害怕的东西。",
            "structure": [
                {"act": "第一幕", "chapters": "1-4", "goal": "打破日常秩序，交出第一件证物"},
                {"act": "第二幕", "chapters": "5-9", "goal": "在追索中互相试探，旧账被逐条翻出"},
                {"act": "第三幕", "chapters": "10-12", "goal": "以代价换取真相，完成一次不可逆的选择"},
            ],
            "volumes": [
                {"seq": 1, "title": "第一幕·雨夜", "intent": "把主人公从日常里拽出来",
                 "arc": "从旁观者变成当事人", "climax": "在仓库里第一次对峙"},
                {"seq": 2, "title": "第二幕·旧账", "intent": "翻出被掩埋的因果",
                 "arc": "信任被反复撕开又缝合", "climax": "第十七级台阶上的停顿"},
                {"seq": 3, "title": "第三幕·回声", "intent": "让选择付出代价",
                 "arc": "从索取真相到承担真相", "climax": "钟楼上的七分钟"},
            ],
            "foreshadows": [
                {"code": "FS-01", "title": "停摆的怀表", "description": "怀表停在三点十七分，与钟楼的七分钟呼应", "planned_payoff_chapter_seq": 11},
                {"code": "FS-02", "title": "口头禅", "description": "主角反复说「再等等」，终章由他人说出", "planned_payoff_chapter_seq": 12},
                {"code": "FS-03", "title": "半张地图", "description": "地图缺失的一半在第一幕末被补上", "planned_payoff_chapter_seq": 8},
                {"code": "FS-04", "title": "第十七级台阶", "description": "台阶上的停顿暗示有人来过", "planned_payoff_chapter_seq": 9},
                {"code": "FS-05", "title": "雨", "description": "雨在第一幕出现，在终章停下", "planned_payoff_chapter_seq": 12},
                {"code": "FS-06", "title": "无名册子", "description": "册子记录的名字在第二幕末被认出一个", "planned_payoff_chapter_seq": 10},
                {"code": "FS-07", "title": "对面的灯", "description": "对面窗户的灯光是暗号", "planned_payoff_chapter_seq": 7},
                {"code": "FS-08", "title": "未寄出的信", "description": "信在终章被读出来", "planned_payoff_chapter_seq": 12},
            ],
            "world_rules": [
                "故事发生在梅雨季的南方小城，通讯时断时续",
                "钟楼的时间由市政统一校准，但有人可以私下拨动",
            ],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)

    def _plan_volume(self, ctx: dict, rnd: random.Random) -> str:
        title = ctx.get("volume_title") or "第二幕·旧账"
        payload = {
            "title": title,
            "intent": "把三个人各自的旧账逐条翻出来，让信任反复被撕开又缝合。",
            "arc": "从互相试探到不得不合作，再从合作重新滑向猜忌。",
            "climax": "在仓库的对峙中，一份被藏了三年的记录被当众展开。",
            "chapters": [],
        }
        count = int(ctx.get("chapter_count") or 6)
        for i in range(count):
            payload["chapters"].append({
                "seq": int(ctx.get("start_seq") or 1) + i,
                "title": self._chapter_title(int(ctx.get("start_seq") or 1) + i, "", rnd),
                "outline": "推进主线事件 " + str(i + 1) + "：让一个新的证据出现，同时让一个人失去一点信任。",
                "goal": "把局势往更坏的方向推一步，但不给读者答案。",
            })
        return json.dumps(payload, ensure_ascii=False, indent=2)

    def _plan_chapter(self, ctx: dict, rnd: random.Random) -> str:
        raw_title = ctx.get("chapter_title") or "第 1 章 雨夜来客"
        seq = int(ctx.get("seq") or 1)
        title = raw_title
        if re.match(r"^第\s*\d+\s*章$", raw_title.strip()) or not raw_title.strip():
            title = "第" + str(seq) + "章 " + self._chapter_title(seq, ctx.get("topic") or "", rnd)
        names = self._names(ctx)
        beats = []
        beat_seeds = [
            ("开场", "雨夜里，主角在门口发现一个不该出现的人。"),
            ("试探", "两人在茶室里互相试探，谁都没有先说真正的来意。"),
            ("转折", "一件旧物被拿出来，气氛骤然收紧。"),
            ("对峙", "争执升级，一句话把过去撕开。"),
            ("余波", "对方离开后，主角在空房间里做出了一个决定。"),
        ]
        for idx, (kind, text) in enumerate(beat_seeds, start=1):
            beats.append({
                "seq": idx,
                "kind": kind,
                "summary": text,
                "goal": "完成「" + kind + "」的功能，并留下一个悬念。",
                "entities": names[:2],
                "must_include": [rnd.choice(_OBJECTS)] if idx in (1, 3) else [],
            })
        payload = {
            "title": title,
            "outline": "本章承担「旧账第一次被揭开」的功能：" + names[0] + "与" + names[-1] +
                       "在一次意外会面中交换了错位的信息，读者由此第一次意识到三年前的事另有隐情。",
            "pov": names[0],
            "goal": "让读者相信：主角知道的比他说出来的多。",
            "conflict": "主角想要维持体面，对方想要一个答案，两者无法同时满足。",
            "turning_point": "对方拿出" + rnd.choice(_OBJECTS) + "的那一刻。",
            "ending_hook": "门关上之后，主角拨通了一个三年没有拨过的号码。",
            "beats": beats,
            "foreshadow_plant": ["FS-04"],
            "foreshadow_payoff": [],
            "target_words": int(ctx.get("word_count") or 2200),
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)

    def _prose(self, ctx: dict, rnd: random.Random) -> str:
        title = ctx.get("chapter_title") or "第一章"
        target = int(ctx.get("word_count") or 2200)
        names = self._names(ctx)
        beats = ctx.get("beats") or []
        place = rnd.choice(_PLACES)
        paragraphs: list[str] = []
        paragraphs.append(
            "雨是从傍晚开始下的。等到" + names[0] + "站在" + place + "门口的时候，"
            "青石板上已经积了一层薄薄的水，映着屋檐下那盏灯，晃晃的。"
        )
        if beats:
            for beat in beats:
                summary = str(beat.get("summary") or "")
                paragraphs.append(self._scene(summary, names, rnd))
                paragraphs.append(self._beat_dialogue(names, rnd))
        guard = 0
        while sum(len(p) for p in paragraphs) < target * 0.92 and guard < 60:
            guard += 1
            paragraphs.append(self._scene(rnd.choice(_TRANSITIONS) + rnd.choice(_SENTENCES), names, rnd))
            paragraphs.append(self._scene(rnd.choice(_SENTENCES), names, rnd))
            if guard % 3 == 0:
                paragraphs.append(self._beat_dialogue(names, rnd))
        paragraphs.append(
            "门在他身后合上，发出一声很轻的响。走廊尽头的灯灭了，"
            "他站在原地，数着心跳，一直数到第十七下，才终于抬手，拨出了那个三年没有拨过的号码。"
        )
        body = "\n\n".join(p for p in paragraphs if p.strip())
        return title + "\n\n" + body

    def _scene(self, seed_text: str, names: list[str], rnd: random.Random) -> str:
        name = rnd.choice(names)
        return (
            seed_text
            + " " + rnd.choice(_ACTIONS).replace("{name}", name)
            + " " + rnd.choice(_SENTENCES)
        )

    def _beat_dialogue(self, names: list[str], rnd: random.Random) -> str:
        name = rnd.choice(names)
        first = rnd.choice(_DIALOGUE).replace("{name}", name)
        second = rnd.choice(_DIALOGUE).replace("{name}", rnd.choice(names))
        if first == second:
            second = "「说完了？」" + name + "问。"
        return first + "\n" + second

    def _review(self, ctx: dict, rnd: random.Random) -> str:
        names = self._names(ctx)
        payload = {
            "scores": {
                "consistency": rnd.randint(78, 92),
                "style": rnd.randint(80, 94),
                "pacing": rnd.randint(74, 90),
                "character_voice": rnd.randint(80, 93),
            },
            "summary": "整体与故事圣经一致，人物动机清晰；有两处细节需要与设定对齐，节奏中段略缓。",
            "issues": [
                {
                    "category": "consistency",
                    "severity": "major",
                    "description": names[0] + "在本章称自己「从未来过这条街」，与第 2 章明确写到其在此处长大相矛盾。",
                    "quote": "我从来没来过这条街。",
                    "suggestion": "改为「这条街和我记忆里的不太一样」，保留暗示而不直接冲突。",
                    "foreshadow_codes": [],
                },
                {
                    "category": "foreshadow",
                    "severity": "minor",
                    "description": "第 4 条伏笔（第十七级台阶）在本章被提及，但未标记回收状态。",
                    "quote": "走到第十七级时，忽然停住。",
                    "suggestion": "在章节末尾把该伏笔标记为 planted，供后续章节规划引用。",
                    "foreshadow_codes": ["FS-04"],
                },
                {
                    "category": "style",
                    "severity": "minor",
                    "description": "连续三段以「他」开头，句式单调。",
                    "quote": "他没有回头。他把外套挂好。他绕过桌角。",
                    "suggestion": "将其中一段改为环境或对方视角切入。",
                    "foreshadow_codes": [],
                },
            ],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)

    def _summary(self, ctx: dict, rnd: random.Random) -> str:
        title = ctx.get("chapter_title") or "本章"
        names = self._names(ctx)
        return (
            "《" + title + "》中，" + names[0] + "在" + rnd.choice(_PLACES) + "与" +
            rnd.choice(names) + "会面，双方围绕" + rnd.choice(_OBJECTS) +
            "互相试探；一次旧事被揭开，主角由此做出主动追查的决定，章末拨出一个三年未拨的号码。"
        )

    def _bible(self, ctx: dict, rnd: random.Random) -> str:
        names = self._names(ctx)
        payload = {
            "entities": [
                {"entity_type": "character", "name": names[0], "aliases": ["老" + names[0][:1]],
                 "summary": names[0] + "，三十七岁，习惯用忙碌回避问题；本章第一次承认自己当年在场。",
                 "attributes": {"age": 37, "occupation": "旧书店经营者", "temper": "克制"},
                 "importance": "major"},
                {"entity_type": "character", "name": names[-1], "aliases": [],
                 "summary": names[-1] + "，来意不明的访客，掌握三年前的记录。",
                 "attributes": {"age": 41, "occupation": "市政档案员"},
                 "importance": "major"},
                {"entity_type": "location", "name": "旧宅的回廊", "aliases": ["回廊"],
                 "summary": "常年潮湿，尽头有一盏时好时坏的灯。", "attributes": {}, "importance": "major"},
                {"entity_type": "item", "name": "停摆的怀表", "aliases": ["怀表"],
                 "summary": "表针停在三点十七分。", "attributes": {"stopped_at": "03:17"}, "importance": "major"},
            ],
            "states": [
                {"entity_name": names[0], "state": {"location": "旧宅", "mood": "压抑", "injured": False},
                 "delta": {"mood": "从回避转为决意"}},
            ],
            "relations": [
                {"from": names[0], "to": names[-1], "relation_type": "old_ally",
                 "description": "三年前共用一份记录，之后断了联系。"},
            ],
            "timeline": [
                {"title": "雨夜会面", "story_time": "第三日 夜", "description": "两人在仓库外第一次见面。"},
            ],
            "foreshadows": [
                {"code": "FS-04", "title": "第十七级台阶", "status": "planted",
                 "description": "主角在第十七级台阶停顿，暗示有人在此等候。",
                 "plant_chapter_seq": int(ctx.get("seq") or 1)},
            ],
            "emotions": [{"entity_name": names[0], "emotion": _EMOTIONS[0]}],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)

    def _rewrite(self, ctx: dict, rnd: random.Random) -> str:
        text = (ctx.get("text") or "").strip()
        instruction = (ctx.get("instruction") or "更克制一些").strip()
        if not text:
            return self._prose(ctx, rnd)
        sentences = [s for s in re.split(r"(?<=[。！？])", text) if s.strip()]
        head = sentences[: max(1, len(sentences) // 2)]
        tail = sentences[len(head):]
        rewritten = [
            "（按「" + instruction + "」调整）",
            "".join(head).replace("忽然", "慢慢地"),
            rnd.choice(_SENTENCES) + "".join(tail),
        ]
        return "\n".join(rewritten)
