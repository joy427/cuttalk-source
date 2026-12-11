"""Preserve a goal, the required actions, conditions and the recorded result."""

import math
import re

import clip_complete as spoken


GOAL = re.compile(
    r"(?:今天|这次|本期|下面|这个教程).{0,18}(?:演示|教你|带你|实测|手把手)"
    r".{0,20}(?:怎么|如何|做|搭|安|校准|修|折|拼|绑|量|测|做出|换|连接|操作|设置)|"
    r"\b(?:i(?:'ll| will)|we(?:'ll| will)|this tutorial(?: will)?)\s+(?:show (?:you )?how to|demonstrate how to)\b|"
    r"^(?:how to|如何)(?:\s+(?:make|build|set|fold|repair|test|check|fit|connect|replace|weigh)\b|"
    r".{0,12}(?:制作|安装|校准|修复|折叠|调试|设置|测量|称(?!呼|赞|为)))",
    re.I,
)
ACTION = re.compile(
    r"(?:先[把将]|再[把将]|拧|插入|折|按(?:下|住|动|.{0,12}键)|剪开|夹紧|合上|旋转|连接|放[入到置在]|涂|固定|打开|关闭|校准|"
    r"测量|翻转|切换|拉|推|拖动|抬|装上|绑|搅|倒入|对齐)|"
    r"\b(?:press|hold|fold|align|attach|insert|connect|tighten|turn|slide|place|cut|mix|pour|"
    r"open|close|select|tap|move|calibrate|measure|lock|pull|push|check|set)\b", re.I,
)
ORDER = re.compile(r"^(?:[（(]?第[一二两三四五六七八九十0-9]+步|步骤\s*\d+|首先|先[把将]|再[把将]|然后|接着|最后[把将]|"
                   r"(?:step\s+\d+|first|second|third|next|then|finally)\b)", re.I)
CONDITION = re.compile(
    r"(?:开始(?:之)?前|操作前|动手前|称重前|准备(?:好|一|个)|前提是|只(?:能|适用|在|支持)|只有.{1,40}才|必须|切勿|千万别|不要|不得|不能|否则|"
    r"如果.{1,32}(?:就|会|得|须|才能)|(?:失败|不合格|没成功)的(?:话|情况))|"
    r"\b(?:before (?:you|we) (?:begin|start|turn|press|insert)|must|never|do not|don['’]t|"
    r"unless|only (?:if|when|after|on)|won['’]t work|if.{1,55}(?:will|you need|you must)|otherwise)\b", re.I,
)
OUTCOME = re.compile(
    r"(?:现在.{0,15}(?:可以看到|已经|实测)|(?:测试|实测|测量|验收)结果|实际测得|我(?:们)?测得|"
    r"成功(?:了|完成|连接|显示|点亮|落地|通过)|(?:做|装|折|调|接)好了|(?:校准|测试|连接|安装)(?:成功|通过|完成)|"
    r"测试未通过|实测.{0,20}(?:达到|通过|成功|稳定|不漏|没有))|"
    r"\b(?:now (?:you can see|it works|it is|the result)|(?:the )?test (?:confirmed|showed|passed|failed)|"
    r"we measured|it now (?:fits|works|shows|lights|holds)|(?:it|we) (?:successfully|finally)\s+\w+)\b", re.I,
)
DEFERRED = re.compile(r"(?:接下来|后面|下一期|稍后)(?:再|会|将).{0,12}(?:验证|展示|试)|下面就可以|"
                      r"\b(?:will|would|should) (?:test|confirm|see|work)\b", re.I)


def layout_spans(units, selected):
    spans = []
    for i in sorted(selected):
        unit = units[i]
        if spans and i == spans[-1][2][-1]+1 and unit.start - spans[-1][1] <= 1.8:
            start, end, run = spans[-1]
            spans[-1] = start, max(end, unit.end), [*run, i]
        else:
            spans.append((unit.start, unit.end, [i]))
    return spans


def length(spans):
    return sum(b-a for a, b, _ in spans)


def procedure_result(units, first, selected, required, steps, outcome, duration, budget):
    spans = layout_spans(units, selected)
    supported_steps = [index for index in steps if index in selected]
    omitted = [index for index in required if index not in selected]
    complete = outcome in selected and len(supported_steps) == len(steps) and not omitted
    roles = {first: "hook", **{index:"explain" for index in supported_steps}}
    roles.update({index:"context" for index in required if index in selected and index != first and index not in roles})
    if outcome in selected:
        roles[outcome] = "end"
    trace = [spoken.evidence(units[index], role) for index, role in sorted(roles.items())]
    title = spoken.title_text(units[first].text)
    if title == "完整成片":
        title = spoken.compact_text(units[first].text, 66)
    sections = []
    for i, (a,b,run) in enumerate(spans):
        role = "hook" if i == 0 else "end" if outcome in run else "explain"
        shown = next((j for j in run if j in roles), run[0])
        sections.append(dict(start=a,end=b,role=role,note=spoken.short_label(units[shown].text,roles.get(shown,"explain")),
                             locked=False))
    warnings = []
    if outcome is None:
        warnings.append("识别到目标和操作步骤，原片中未找到可靠的实际结果。请核对成片结尾。")
    elif not complete:
        warnings.append("当前时长不足以同时保留必要条件、步骤和实际结果。请复核省略项或延长成片。")
    beats = spoken.story_beats(trace, spans)
    for beat, index in zip(beats, sorted(roles)):
        if index in required and index != first:
            beat["purpose"] = "condition"
        elif index in supported_steps:
            beat["purpose"] = "step"
    return dict(title=title, hook="", segments=sections, facts=[], edits={}, layout="general", caption="classic",
                placement="auto", subtitle_mode="auto", method="本地规则 · 实操教程", evidence=trace,
                coverage=dict(complete=complete,status="complete" if complete else "review",scope="procedure",
                              duration=round(length(spans),3),budget=budget,source_duration=duration,topic=title,
                              beats=beats,chapters=[],required_count=len(required),retained_conditions=len(required)-len(omitted),
                              step_count=len(steps),retained_steps=len(supported_steps)),warnings=warnings,
                takeaways=[spoken.evidence(units[outcome],"end")] if complete else [])


def procedure_regions(units):
    pending = []
    for unit in units:
        excluded = spoken.EXCLUDED.match(unit.text)
        if (excluded or spoken.HARD_TOPIC.match(unit.text)) and pending:
            yield pending
            pending = []
        if not excluded:
            pending.append(unit)
    if pending:
        yield pending


def plan(units, duration, budget, key):
    for region in procedure_regions(units):
        for first, opening in enumerate(region[:-3]):
            if not GOAL.search(opening.text) or opening.dependent or opening.end - opening.start > budget * .55:
                continue
            after = range(first+1, len(region))
            stop = next((i for i in after if GOAL.search(region[i].text)), len(region))
            steps = [i for i in range(first+1, stop) if ORDER.search(region[i].text) and ACTION.search(region[i].text)]
            if len(steps) < 2:
                continue
            outcome = next((i for i in range(steps[-1], stop) if OUTCOME.search(region[i].text)
                            and not DEFERRED.search(region[i].text) and not region[i].unfinished and not region[i].question), None)
            stop = outcome+1 if outcome is not None else stop
            while stop < len(region) and CONDITION.search(region[stop].text) and (
                    region[stop].start-region[stop-1].end <= 2.4 or
                    region[stop].start-region[stop-1].end <= 6 and spoken.topical(region[stop],opening.terms)):
                stop += 1
            steps = [i for i in steps if i < stop]
            if key and spoken.focus_relevance(key, opening.terms, opening.text) < .7:
                continue
            required = [i for i in range(first+1, stop) if CONDITION.search(region[i].text)]
            whole = set(range(first, stop))
            spans = layout_spans(region, whole)
            if len(spans) <= spoken.MAX_SEGMENTS and length(spans) <= budget:
                return procedure_result(region, first, whole, required, steps, outcome, duration, budget)
            mandatory = {first, *required, *steps}
            if outcome is not None:
                mandatory.add(outcome)
            selected = set(mandatory)
            for i in mandatory:
                if i > first and (region[i].dependent and i not in steps or region[i-1].unfinished):
                    selected.update(spoken.entry_context(region, i, first))
                selected.update(spoken.tail_context(region, i, stop-1))
            spans = layout_spans(region, selected)
            if len(spans) <= spoken.MAX_SEGMENTS and length(spans) <= budget:
                return procedure_result(region, first, selected, required, steps, outcome, duration, budget)
            # A time-limited draft stays chronological and visibly omits any unproven result.
            prefix = {first}
            for i in range(first+1, stop):
                trial = layout_spans(region, prefix | {i})
                if length(trial) > budget or len(trial) > spoken.MAX_SEGMENTS:
                    break
                prefix.add(i)
            while max(prefix) != first and region[max(prefix)].unfinished:
                prefix.remove(max(prefix))
            return procedure_result(region, first, prefix, required, steps, outcome, duration, budget)
    return None


VISUAL_ROLES = {"goal": "hook", "action": "explain", "result": "end"}


def marked_plan(marks, duration, budget):
    if not isinstance(marks, list) or not 3 <= len(marks) <= 6:
        raise ValueError("请标记目标、实际动作和结果，最多保留 6 段画面。")
    segments, beats, evidence = [], [], []
    offset = previous = 0.
    for index, mark in enumerate(marks):
        kind = "goal" if index == 0 else "result" if index == len(marks)-1 else "action"
        if not isinstance(mark, dict) or mark.get("kind") != kind:
            raise ValueError("请按原片顺序标记目标、动作和结果。")
        a, b, label = mark.get("start"), mark.get("end"), mark.get("label")
        if (type(a) not in (int,float) or type(b) not in (int,float) or not math.isfinite(a) or not math.isfinite(b)
                or not previous <= a < b <= duration or b-a < .6):
            raise ValueError("镜头标记须在原片内，不能重叠，每段至少 0.6 秒。")
        if not isinstance(label,str) or not 1 <= len(label.strip()) <= 52:
            raise ValueError("每段画面需要 1–52 个字符的主题。")
        a,b,label=round(a,3),round(b,3),label.strip()
        role = VISUAL_ROLES[kind]
        segments.append(dict(start=a,end=b,role=role,note=label,locked=True))
        item = dict(start=a,end=b,role=role,kind="visual_mark",label=label)
        evidence.append(item)
        beats.append(dict(item, output_start=round(offset,3),output_end=round(offset+b-a,3),purpose=kind))
        offset += b-a
        previous = b
    if offset > budget + .001:
        raise ValueError("三类画面的合计时长超过上限，请缩短标记范围或提高上限。")
    title=segments[0]["note"]
    return dict(title=title,hook=title,segments=segments,facts=[],edits={},layout="general",caption="classic",
                placement="auto",subtitle_mode="auto",method="按原片镜头标记",evidence=evidence,
                coverage=dict(complete=False,status="review",scope="visual",duration=round(offset,3),budget=budget,
                              source_duration=duration,topic=title,beats=beats,chapters=[]),takeaways=[],
                warnings=["按你标记的实拍画面剪接。请逐段核对动作方向、空间连续性以及最终结果。"])
