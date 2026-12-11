"""Assemble a source-wide story or a short spatial tour from timed quotation evidence."""

from collections import Counter
from dataclasses import dataclass
import math
import re

import clip_complete as spoken
from field_cut import ROOM_TERMS, TOUR_PREVIEW


FILLER = re.compile(r"^(?:各位(?:观众)?大家好|欢迎收看|欢迎来到|(?:hello|hi)(?:[ ,]+(?:all|everyone|there))?[,.! ]*$|"
                    r"(?:how are you|i am doing well)\b|本期.{0,8}赞助)", re.I)
TOUR = re.compile(r"(?:this|our|virtual|audio described)\s+tour\b|(?:\btour of|\bwelcome to (?:the|our)\b)|"
                  r"带你(?:看|逛)|今天看(?:一套|这套)|欢迎参观|房源带看", re.I)
ROOM_ENTRY = re.compile(r"^(?:the|a|an|our|this|president|mrs\.|mr\.)\b|^(?:这里是|接下来(?:是|到)|现在(?:到|是)|这是|从)", re.I)
ROOM_PREFIX = re.compile(r"^(?:这里是|接下来(?:是|到)|现在(?:到|是)|这是|从)")
ROOM_SUBJECT = re.compile(r"\b(?:is|was|has|measures|contains|features|extends|were|grew|sits)\b|(?:的?面积|有|是|位于|分为|可以看到)", re.I)
NAMES = (("书房与办公区", re.compile(r"\b(?:office|study|library|den)\b|办公室|书房", re.I)),
         *[pair for pair in ROOM_TERMS if pair[0] not in ("房源概况", "周边配套", "窗景与采光")])
QUOTED_PLACE = re.compile(r'(?:known (?:today )?as|called) (?:the )?["“]([^"”]{4,65})["”]', re.I)
ROOM_MOVE = re.compile(r"\b(?:leads?|opens?|enters?|walk(?:ing)?)\s+(?:directly\s+)?(?:from|into|to|through)\b|"
                       r"(?:通往|走进|进入|推门(?:就是|可到))", re.I)
QUESTION_SHIFT = re.compile(r"(?:我(?:们)?想(?:问|知道)|请问|(?:您|你)(?:怎么|如何|认为)|"
                            r"(?:浦东)?今天.{0,10}[？?]|\b(?:can|could|would) you\b|\bwhat (?:is|are|has)\b)", re.I)
SPEAKER_TURN = re.compile(r"(?:oh (?:fantastic|excellent|great)|(?:excellent|great|okay)[, ]+thank you|"
                          r"next question|final question|下一(?:个)?问|最后一个问题|感谢您的回答)", re.I)
ANSWER_TURN = re.compile(r"^(?:sure|well|yes|no)[, ]|^(?:是的|对[,，]|好的[,，])", re.I)
CONTRAST = re.compile(r"\b(?:as opposed to|rather than|in contrast|unlike|in comparison)\b|而不是|相反|与.{1,16}不同", re.I)
CALLBACK = re.compile(r"\b(?:as (?:we|i) (?:said|saw)|going back to|in short|in summary|ultimately|the result is)\b|"
                      r"回到开头|前面提到|归根结底|综上|总结(?:一下|起来)|所以答案", re.I)
WIDE_SUBJECT = re.compile(r"全球|各国|多国|许多国家|(?:很多|多个|不同的?|等等)国家|面临的问题也都类似|"
                          r"\b(?:around the world|globally|worldwide|(?:several|many|different) countries)\b", re.I)
RECAP = re.compile(r"说到底|归根结底|说到最后|总结一下|这就(?:解释|说明)|"
                   r"\b(?:all of this|taken together|ultimately|in summary|this explains)\b", re.I)
CONDITION = re.compile(r"(?:的时候|之后)[。.!]?$|\b(?:if|when|unless)\b[^.!?]{1,60}[.!]?$", re.I)
EXPLANATION = re.compile(r"区别(?:是|在于)|为什么|(?:可以|简单的)理解[成为]|意思就是说|"
                         r"由.{2,24}决定|不是.{1,25}(?:而是|还要)|"
                         r"\b(?:the difference|the reason|in other words|depends on)\b", re.I)
NEW_EXAMPLE = re.compile(r"有一(?:段|个).{0,12}(?:对话|故事|例子)|(?:回|看)到(?:刚才|上面|前面)|"
                         r"\b(?:there is a story|here is an example|let me tell you)\b", re.I)
COUNTERPOINT = re.compile(r"^(?:(?:但(?:你要)?|不过|可是).{0,8}(?:单|仅|只靠|光靠)|"
                          r"而且就算|(?:but|however)[, ]+.{0,28}\b(?:only|alone|even if)\b)", re.I)
COUNTER_RESULT = re.compile(r"不合理|不够|矛盾|有.{0,5}疑点|解释不了|不能解释|不足以解释|[这那](?:并)?不代表|"
                            r"\b(?:does not explain|is not enough|cannot account for)\b", re.I)
TUTORIAL = re.compile(r"\b(?:apply|applies|application|example|tool|modeling|modelling|analysis|process)\b|"
                      r"模型|模拟|实测|实验|用途|应用|演示", re.I)
INTERVIEW = re.compile(r"我是记者|现场采访|在本期.{0,10}访谈|(?:今天我们|今天特地)邀请|"
                       r"\b(?:interviewer|welcome to the podcast|thanks for joining us|our guest today|"
                       r"giving us this interview|i['’]m here with)\b", re.I)
SPEAKER = re.compile(r"^([A-Z][a-z]+(?: [A-Z][a-z]+)?):\s")
DEFINITION = re.compile(r"^([A-Za-z][A-Za-z -]{3,40}?)\s+(?:is|are|refers to|means|applies)\b")
PHATIC = re.compile(r"\b(?:how are you|how is it going|can you hear me)\b|你好吗|最近好吗|听得见吗", re.I)
CN_ASK_FILLER = re.compile(r"^(?:那么[，, ]*)?(?:我们|我)(?:就)?想(?:知道|问(?:一下)?)[，, ]*(?:就是)?")
EN_ASK_FILLER = re.compile(r"^(?:can|could|would) you (?:please )?(?:share|explain|tell us about|describe) "
                          r"(?:some |the |your )?", re.I)
EN_ASK_TAIL = re.compile(r"\b(?:created by|provided by|with the community|so far)\b", re.I)
VAGUE_ASK = re.compile(r"^(?:(?:那|那么|所以)[，, ]*)?(?:(?:您|你)(?:会)?(?:怎么|如何)(?:理解|看待|解释|看)|"
                       r"什么叫)(?:这个|这件|这种|这一|它|那种|那个)|"
                       r"^(?:包括|然后)[^。！？?]{0,48}(?:它的|它在|这个|这项)|"
                       r"^(?:what (?:is|does)|how do you see) (?:this|that|it)\b", re.I)
ACTION = re.compile(r"实测|测试|试一次|换上|打开|测量|对照|演示|门口|走进|镜头|试验|\b(?:build|test|measure|"
                    r"experiment|walk|showed|tried|installed|before and after)\b", re.I)
OBSERVATION = re.compile(r"观察(?:到|了)|测得|实测|当.{2,40}时|\b(?:observed|measured|reproduced|when)\b", re.I)
QUALIFIED = re.compile(r"在.{1,14}条件|仅|不代表|并不|并非|约|除非|至少|至多|\b(?:unless|only|at least|at most|"
                       r"approximately|probably|may|in this case|for this group)\b", re.I)


@dataclass(frozen=True)
class Chapter:
    start: int
    end: int
    partition: int


def source_chapters(regions):
    """Group long transcripts into local neighborhoods while recording hard boundaries."""
    units, chapters = [], []
    for partition, region in enumerate(regions):
        start = len(units)
        for index, unit in enumerate(region):
            if index and not unit.dependent and len(units) - start >= 3:
                window = unit.start - units[start].start
                if window >= 80 or (window >= 42 and not spoken.topical(unit, units[-1].terms, minimum=3)):
                    chapters.append(Chapter(start, len(units), partition))
                    start = len(units)
            units.append(unit)
        chapters.append(Chapter(start, len(units), partition))
    return units, chapters


def usable(unit):
    return unit.terms and not FILLER.match(unit.text) and not spoken.ANSWER_PROMISE.search(unit.text)


def connected(unit, anchor, weights):
    shared = unit.terms & anchor
    return len(shared) >= 2 and sum(weights[term] for term in shared) >= 4.1


def passage(units, i, low, high):
    start = min(spoken.entry_context(units, i, low))
    stop = max(spoken.tail_context(units, i, high))
    if start > low and QUALIFIED.match(units[start].text):
        start -= 1
    if units[start].dependent or not usable(units[start]) or units[stop].unfinished:
        return frozenset()
    return frozenset(range(start, stop + 1))


def selected_spans(units, selected, partitions):
    spans = []
    for i in sorted(selected):
        if spans and i == spans[-1][-1][-1] + 1 and partitions[i] == partitions[i - 1] and (
                units[i].start - units[i-1].end <= 3):
            start, end, run = spans[-1]
            spans[-1] = (start, max(end, units[i].end), [*run, i])
        else:
            spans.append((units[i].start, units[i].end, [i]))
    return spans


def build_result(units, chapters, spans, markers, duration, maximum, scope, title, *, closing=None):
    trace = [spoken.evidence(units[i], role) for i, role in markers]
    if closing is not None:
        trace[-1] = spoken.evidence(closing, "end")
    positions = ["hook"] if len(spans) == 1 else ["hook", *(["explain"] * (len(spans) - 2)), "end"]
    notes = {"hook": "保留原片开场", "explain": "保留关键内容", "end": "保留原片结果"}
    ranges = [dict(start=a, end=b, role=role, note=notes[role], locked=False)
              for (a, b, _), role in zip(spans, positions)]
    chosen = []
    for chapter in chapters:
        a, b = units[chapter.start].start, units[chapter.end-1].end
        kept = sum(max(0, min(end, b) - max(start, a)) for start, end, _ in spans)
        if kept > 0:
            chosen.append(dict(start=a, end=b, title=spoken.short_label(units[chapter.start].text, "context"),
                               kept_seconds=round(kept, 3), selected=True))
    beats = spoken.story_beats(trace, spans)
    coverage = dict(complete=True, status="complete", scope=scope, duration=round(sum(b-a for a,b,_ in spans), 3),
                    budget=maximum, source_duration=duration, topic=title, chapter_count=len(chapters),
                    covered_chapters=len(chosen), source_range=[spans[0][0], spans[-1][1]],
                    included_units=sum(len(indices) for _, _, indices in spans), topic_units=len(units),
                    chapters=chosen, beats=beats)
    warnings = ["导览精华保留入选空间与原片顺序。原片还有其他空间。"] if scope == "route" else []
    if len(spans) > 1:
        warnings.append("原片有跨段剪接，请核对省略部分是否影响语境。")
    if not spoken.closing_boundary(units, spans[-1][2][-1]):
        coverage.update(complete=False, status="review")
        warnings.append("原片字幕在结尾附近断句不明，请回听最后一句。")
    return dict(title=title, hook="", segments=ranges, facts=[], edits={}, layout="auto", caption="classic",
                placement="auto", subtitle_mode="auto", method=spoken.METHOD, evidence=trace,
                coverage=coverage, warnings=warnings,
                takeaways=[trace[-1]] if coverage["complete"] and scope != "route" else [])


def plan_tour(units, chapters, partitions, tops, duration, maximum):
    early = [i for i, unit in enumerate(units) if unit.start <= min(78, duration * .22)]
    named = next((QUOTED_PLACE.search(units[i].text) for i in early if QUOTED_PLACE.search(units[i].text)), None)
    if not any(TOUR.search(units[i].text) for i in early):
        return None
    route = []
    selected = set()
    opening = next((i for i in early if usable(units[i]) and not units[i].dependent and len(units[i].terms) >= 5), None)
    if opening is None:
        return None
    intro = [i for i in early if opening <= i <= opening + 3 and units[i].end - units[opening].start <= min(23, maximum * .27)]
    if not intro:
        return None
    selected.update(intro)
    for i in range(intro[-1] + 1, len(units)):
        unit = units[i]
        if unit.start < units[intro[-1]].end + 2 or not ROOM_ENTRY.search(unit.text) or TOUR_PREVIEW.search(unit.text):
            continue
        subject = ROOM_SUBJECT.split(ROOM_PREFIX.sub("", unit.text), maxsplit=1)[0][:72]
        names = [label for label, pattern in NAMES if pattern.search(subject)]
        if len(names) != 1 or any(label == names[0] for _, label in route):
            continue
        chapter = chapters[tops[i]]
        chunk = passage(units, i, chapter.start, chapter.end - 1)
        if not chunk or min(chunk) <= max(selected):
            continue
        if i + 1 < chapter.end and units[i + 1].end - units[i].start <= 18 and (
                units[i + 1].dependent or len(units[i].terms) < 9):
            chunk |= passage(units, i + 1, chapter.start, chapter.end - 1)
        spans = selected_spans(units, selected | chunk, partitions)
        if summation(spans) > maximum or len(spans) > 5:
            continue
        selected.update(chunk)
        route.append((i, names[0]))
        if len(route) >= 4:
            break
    spans = selected_spans(units, selected, partitions)
    if len(route) < 3 or len(spans) < 3:
        return None
    markers = [(opening, "context"), *[(i, "explain") for i, _ in route[:-1]], (route[-1][0], "end")]
    title = named[1].rstrip(" ,.。").strip() if named else spoken.title_text(units[opening].text)
    result = build_result(units, chapters, spans, markers, duration, maximum, "route", title)
    for beat, (_, room) in zip(result["coverage"]["beats"][1:], route):
        beat["label"] = room
    result["layout"] = "property"
    return result


def summation(spans):
    return sum(end - start for start, end, _ in spans)


def focus_rank(key, unit):
    if not key:
        return 1
    if key in unit.text.casefold():
        return 2
    words = spoken.terms(key)
    return int(bool(words) and words <= unit.terms)


def titles_question(unit, key):
    candidates = re.findall(r"[^。！？.!?]+[？?]", unit.text)
    precise = [part.strip() for part in candidates if not key or spoken.focus_relevance(key, spoken.terms(part), part) >= .7]
    text = CN_ASK_FILLER.sub("", precise[0] if precise else unit.text).strip()
    title = spoken.title_text(text)
    if title == "完整成片":
        # Keep the subject of an open-ended prompt, even when its full sentence exceeds the title width.
        if EN_ASK_FILLER.match(text):
            lead = EN_ASK_TAIL.split(EN_ASK_FILLER.sub("", text), maxsplit=1)[0].strip(" .,?!")
            if 4 <= len(lead) <= 56:
                return lead[:1].upper() + lead[1:]
        if key:
            return key[:1].upper() + key[1:]
        if text.isascii() and text.endswith("?"):
            words = re.findall(r"[A-Za-z][A-Za-z-]*", text)[-4:]
            if len(words) == 4 and words[-1].lower() not in ("it", "that", "this", "them", "you", "us"):
                phrase = " ".join(words)
                return phrase[:1].upper() + phrase[1:]
    return title


def plan_question(units, chapters, partitions, key, duration, maximum):
    anchors = [i for i, unit in enumerate(units) if unit.question and not PHATIC.search(unit.text) and
               (key or not VAGUE_ASK.match(unit.text)) and
               len(unit.terms) >= 4 and focus_rank(key, unit) and
               (spoken.OPEN_ASK.match(unit.text) or QUESTION_SHIFT.search(unit.text) or
                spoken.QUESTION.search(unit.text)) and usable(unit)]
    best = None
    for i in anchors:
        unit = units[i]
        first = i
        if i and not SPEAKER_TURN.search(unit.text) and (unit.dependent or units[i-1].unfinished) and partitions[i] == partitions[i-1] and (
                unit.end - units[i-1].start <= min(31, maximum * .4)):
            first = i - 1
        end = i
        for j in range(i + 1, len(units)):
            next_unit = units[j]
            if partitions[j] != partitions[i] or next_unit.end - units[first].start > maximum:
                break
            if (next_unit.question and (SPEAKER_TURN.search(next_unit.text) or (
                    QUESTION_SHIFT.search(next_unit.text) and not ANSWER_TURN.match(next_unit.text))) and
                    (not units[j-1].unfinished or next_unit.start-unit.end > 12)):
                break
            if not usable(next_unit):
                break
            end = j
        if end < i + 2:
            continue
        closed = [j for j in range(i + 2, end + 1) if spoken.closing_boundary(units, j) and not units[j].question]
        review_end = (not closed and bool(key) and end - i <= 7 and end + 1 < len(units)
                      and units[end + 1].question and (QUESTION_SHIFT.search(units[end + 1].text)
                                                      or SPEAKER_TURN.search(units[end + 1].text)))
        if not closed and not review_end:
            continue
        strong_ends = [j for j in closed if units[j].statement or CALLBACK.search(units[j].text) or
                       re.match(r"^(?:it is about|what (?:we|it) (?:need|means)|这就是|也就是说)", units[j].text, re.I)]
        direct_ends = [j for j in closed if units[j].reason and spoken.topical(units[j], unit.terms | spoken.terms(key))]
        stop = end if review_end else (strong_ends or direct_ends or closed)[-1]
        local = list(range(first, stop+1))
        spans = [(units[first].start, units[stop].end, local)]
        middle = sorted(range(i + 1, stop), key=lambda j: (
            not (units[j].reason or units[j].fact or TUTORIAL.search(units[j].text)), j))[:2]
        score = (focus_rank(key, unit) * 4 + min(4, stop - i) + 1.8 * bool(strong_ends)
                 - 1.7 * units[stop].unfinished - (1.1 * unit.start / duration if not key else 0))
        if best is None or score > best[0]:
            markers = [(i, "hook"), *[(j, "explain") for j in sorted(middle)], (stop, "end")]
            best = score, spans, markers, titles_question(unit, key)
    if best:
        _, spans, markers, title = best
        return build_result(units, chapters, spans, markers, duration, maximum, "question", title)
    return None


def plan_room(units, chapters, partitions, key, duration, maximum):
    if not any(pattern.fullmatch(key) or label == key for label, pattern in NAMES):
        return None
    route = [i for i, unit in enumerate(units) if focus_rank(key, unit) and ROOM_MOVE.search(unit.text)]
    for begin, end in zip(route, route[1:]):
        if (partitions[begin] != partitions[end] or units[end].end - units[begin].start > maximum - 2 or
                not 2 <= end-begin <= 24):
            continue
        # Arrival and departure must surround an actual description of the focused place.
        center = next((i for i in range(begin + 1, end) if focus_rank(key, units[i]) and
                       (units[i].fact or ROOM_ENTRY.search(units[i].text))), None)
        after = next((i for i in range(end+1, min(end+4, len(units))) if not units[i].unfinished and
                      not units[i].question and units[i].end - units[begin].start <= maximum), None)
        if center is None or after is None:
            continue
        spans = [(units[begin].start, units[after].end, list(range(begin, after+1)))]
        result = build_result(units, chapters, spans, [(begin, "hook"), (center, "explain"),
                              (end, "explain"), (after, "end")], duration, maximum, "route",
                              spoken.title_text(units[center].text))
        result["layout"] = "property"
        labels = [short_route_label(units[i].text, key) for i in (begin, center, end, after)]
        for beat, label in zip(result["coverage"]["beats"], labels):
            beat["label"] = label
        return result
    return None


def short_route_label(text, key):
    for label, pattern in NAMES:
        if pattern.search(text) or pattern.fullmatch(key):
            return label
    return "路线"


def plan_comparison(units, chapters, partitions, key, duration, maximum, weights):
    for i, contrast in enumerate(units):
        if not focus_rank(key, contrast) or not CONTRAST.search(contrast.text) or i + 2 >= len(units):
            continue
        right = units[i+1]
        if not usable(right) or right.question or right.dependent or right.unfinished:
            continue
        if not (contrast.terms & right.terms) or not -.08 <= right.start - contrast.end <= .42:
            continue
        first = min(spoken.entry_context(units, i, max(i-3, 0)))
        if units[first].dependent or partitions[first] != partitions[i+1]:
            continue
        stop = i+1
        for j in range(i+2, min(i+5, len(units))):
            if partitions[j] != partitions[i] or units[j].end - units[first].start > maximum * .8:
                break
            if units[j].question:
                break
            if TUTORIAL.search(units[j].text) and not units[j].unfinished:
                stop = j
                break
        if stop == i+1:
            continue
        early = [j for j in range(first) if units[j].start < min(duration*.24, 75) and usable(units[j]) and
                 not units[j].dependent and not units[j].unfinished and connected(units[j], right.terms, weights) and
                 units[stop].end - units[first].start + units[j].end-units[j].start <= maximum]
        if not early:
            continue
        begin = max(early, key=lambda j: (len(units[j].terms & right.terms), -j))
        spans = selected_spans(units, {begin, *range(first, stop+1)}, partitions)
        markers = [(begin, "context"), (i, "explain"), (i+1, "explain"), (stop, "end")]
        title = spoken.title_text(right.text)
        if title == "完整成片":
            subject = DEFINITION.match(right.text)
            title = (subject[1] + " vs. " + key if subject and key.isascii() and 2 <= len(key) <= 27
                     else (subject[1] if subject else key[:1].upper() + key[1:]))
        if not title:
            continue
        return build_result(units, chapters, spans, markers, duration, maximum, "comparison", title)
    return None


def plan_focused(regions, duration, maximum, weights, key):
    units, chapters = source_chapters(regions)
    partitions = [chapter.partition for chapter in chapters for _ in range(chapter.start, chapter.end)]
    return (plan_room(units, chapters, partitions, key, duration, maximum)
            or plan_question(units, chapters, partitions, key, duration, maximum)
            or plan_comparison(units, chapters, partitions, key, duration, maximum, weights))


def plan_recap(units, chapters, partitions, duration, maximum, weights):
    """Keep an opening, explanatory passages, and a late recap of the same broad subject."""
    first = next((i for i, unit in enumerate(units) if unit.start < min(90, duration * .18)
                  and spoken.clean_entry(units, i) and WIDE_SUBJECT.search(unit.text)), None)
    if first is None:
        return None
    opening = units[first]
    intro_end = max((i for i in range(first, len(units)) if partitions[i] == partitions[first]
                    and units[i].end - opening.start <= min(18, maximum * .24)
                    and spoken.closing_boundary(units, i)), default=None)
    if intro_end is None:
        return None
    intro = range(first, intro_end + 1)
    subject = set().union(*(units[i].terms for i in intro))
    recaps = []
    for i, unit in enumerate(units):
        if unit.start < duration * .56 or not spoken.clean_entry(units, i) or not WIDE_SUBJECT.search(unit.text):
            continue
        topic = set()
        callback = False
        for j in range(i, len(units)):
            line = units[j]
            if partitions[i] != partitions[j] or line.end - unit.start > min(30, maximum * .42) or line.question:
                break
            topic.update(line.terms)
            callback |= bool(RECAP.search(line.text))
            if NEW_EXAMPLE.search(line.text):
                break
            if (not callback or j <= i or line.end - unit.start < 7
                    or not spoken.closing_boundary(units, j) or CONDITION.search(line.text)):
                continue
            overlap = topic & subject
            if len(overlap) < 3 or len(line.terms) < 5:
                continue
            score = sum(weights[t] for t in overlap) + 1.8 * len(line.terms & subject) - .65 * (j - i)
            recaps.append((score, -j, i))
    if not recaps:
        return None
    _, neg_final, recap = max(recaps)
    final = -neg_final
    ending = range(recap, final + 1)
    payoff = set().union(*(units[i].terms for i in ending))
    subject |= payoff
    selected = set(intro) | set(ending)
    explain = []
    # Preserve an actual question and its causal explanation as one passage.
    for i in range(intro_end + 1, recap):
        question = units[i]
        if question.start > min(duration * .32, opening.start + 280):
            break
        if (not question.question or not spoken.WHY.search(question.text) or not WIDE_SUBJECT.search(question.text)
                or len(question.terms & subject) < 2 or not spoken.clean_entry(units, i)):
            continue
        choices = []
        for j in range(i + 1, min(i + 13, recap)):
            if (partitions[i] != partitions[j] or units[j].question or COUNTERPOINT.search(units[j].text)
                    or units[j].end - question.start > maximum * .33):
                break
            if spoken.closing_boundary(units, j) and any(x.reason for x in units[i+1:j+1]):
                choices.append(j)
        if choices:
            answer_end = choices[-1]
            selected.update(range(i, answer_end + 1))
            explain.append(i)
            break
    # Keep the original nearby mechanism or distinction for a larger budget.
    for i in range(max(selected - set(ending)) + 1, recap):
        line = units[i]
        if line.start > min(duration * .40, opening.start + 320):
            break
        if not spoken.clean_entry(units, i) or not EXPLANATION.search(line.text) or len(line.terms & subject) < 3:
            continue
        choices = [j for j in range(i + 1, min(i + 12, recap))
                   if partitions[j] == partitions[i] and 5 <= units[j].end - line.start <= min(38, maximum * .37)
                   and spoken.closing_boundary(units, j) and (units[j].reason or units[j].statement)
                   and not any(NEW_EXAMPLE.search(earlier.text) for earlier in units[i:j+1])]
        for j in sorted(choices, key=lambda j: (units[j].statement, j), reverse=True):
            extra = set(range(i, j + 1))
            if summation(selected_spans(units, selected | extra, partitions)) <= maximum + .001:
                selected.update(extra)
                explain.append(i)
                break
        if explain and explain[-1] == i:
            break
    if len(explain) == 2:
        answer_topic = set().union(*(units[i].terms for i in range(explain[0], answer_end + 1)))
        counterpoints = []
        for i in range(answer_end + 1, explain[1]):
            unit = units[i]
            if not COUNTERPOINT.search(unit.text) or len(unit.terms & answer_topic) < 3:
                continue
            for j in range(i, explain[1]):
                closing = units[j]
                if partitions[i] != partitions[j] or closing.end - unit.start > min(68, maximum * .40):
                    break
                if not spoken.closing_boundary(units, j) or not (COUNTER_RESULT.search(closing.text) or j == i and closing.reason):
                    continue
                chunk = set(range(i, j + 1))
                if summation(selected_spans(units, selected | chunk, partitions)) <= maximum + .001:
                    counterpoints.append((bool(COUNTER_RESULT.search(closing.text)), -i, j, chunk))
        if counterpoints:
            _, start, _, chunk = max(counterpoints, key=lambda c: c[:3])
            selected.update(chunk)
            explain.insert(1, -start)
    spans = selected_spans(units, selected, partitions)
    if not explain or not 3 <= len(spans) <= spoken.MAX_SEGMENTS or summation(spans) > maximum + .001:
        return None
    markers = [(first, "context"), *[(i, "explain") for i in explain], (final, "end")]
    effect = next((i for i in ending if RECAP.search(units[i].text)), recap)
    closure = spoken.build_unit([part for i in range(effect, final + 1) for part in units[i].parts])
    return build_result(units, chapters, spans, markers, duration, maximum, "mainline",
                        spoken.title_text(opening.text), closing=closure)


def plan_mainline(regions, duration, maximum, weights):
    units, chapters = source_chapters(regions)
    parents = [j for j, chapter in enumerate(chapters) for _ in range(chapter.start, chapter.end)]
    partitions = [chapters[parent].partition for parent in parents]
    if tour := plan_tour(units, chapters, partitions, parents, duration, maximum):
        return tour
    opening_units = [unit for unit in units if unit.start < min(110, duration * .23)]
    speakers = {name[1] for unit in opening_units if (name := SPEAKER.match(unit.text))}
    if len(speakers) >= 2 or any(INTERVIEW.search(unit.text) for unit in opening_units):
        return plan_question(units, chapters, partitions, "", duration, maximum)
    if recap := plan_recap(units, chapters, partitions, duration, maximum, weights):
        return recap
    if comparison := plan_comparison(units, chapters, partitions, "", duration, maximum, weights):
        return comparison
    if len(chapters) < 3:
        return None
    start_limit = units[0].start + min(112, duration * .24)
    usable_starts = [i for i, unit in enumerate(units) if unit.start <= start_limit and usable(unit) and
                     spoken.clean_entry(units, i) and
                     2.5 <= unit.end-unit.start <= maximum * .42]
    early = sorted(usable_starts, key=lambda i: (not units[i].question, i))[:12]
    answers = [i for i, unit in enumerate(units) if usable(unit) and not unit.question and
               (unit.statement or unit.reason) and spoken.closing_boundary(units, i)]
    best = None
    for first in early:
        opening = units[first]
        front = chapters[parents[first]]
        intro = passage(units, first, first, front.end - 1)
        if not intro:
            continue
        background = units[first+1:min(front.end, first+3)]
        thread = opening.terms | frozenset(term for unit in background for term in unit.terms)
        enders = [i for i in answers if parents[i] - parents[first] >= 2 and
                  units[i].start - opening.end >= min(66, duration * .23) and
                  connected(units[i], opening.terms, weights) and
                  (not opening.question or CALLBACK.search(units[i].text))]
        enders = sorted(enders, key=lambda i: (units[i].statement, len(units[i].terms & opening.terms), i),
                        reverse=True)[:7]
        for final in enders:
            ending = units[final]
            tail = chapters[parents[final]]
            conclusion = passage(units, final, tail.start, tail.end - 1)
            if not conclusion:
                continue
            if WIDE_SUBJECT.search(opening.text) and not any(WIDE_SUBJECT.search(units[i].text) for i in conclusion):
                continue
            shared = opening.terms & ending.terms
            pivot = thread | ending.terms
            selected = set(intro | conclusion)
            retained = selected_spans(units, selected, partitions)
            if summation(retained) > maximum * .72:
                continue
            supports = []
            for j in range(parents[first] + 1, parents[final]):
                chapter = chapters[j]
                candidates = []
                for i in range(chapter.start, chapter.end):
                    unit = units[i]
                    if not usable(unit) or unit.question or not connected(unit, pivot, weights) or (
                            not (unit.fact or unit.reason or unit.step or ACTION.search(unit.text)
                                 or OBSERVATION.search(unit.text))):
                        continue
                    overlap = unit.terms & shared
                    if not overlap and not (connected(unit, opening.terms, weights) and connected(unit, ending.terms, weights)):
                        continue
                    chunk = passage(units, i, chapter.start, chapter.end - 1)
                    if not chunk:
                        continue
                    value = sum(weights[term] for term in overlap) + 1.7 * unit.fact + 1.8 * unit.reason + unit.step
                    length = units[max(chunk)].end - units[min(chunk)].start
                    candidates.append((value / math.sqrt(max(1, length)), i, chunk))
                if candidates:
                    supports.append(max(candidates, key=lambda item: (item[0], -item[1])))
            kept = []
            seen = Counter()
            for value, i, chunk in sorted(supports, key=lambda c: (-c[0], c[1])):
                expanded = selected_spans(units, selected | chunk, partitions)
                if summation(expanded) > maximum or len(expanded) > spoken.MAX_SEGMENTS:
                    continue
                terms = units[i].terms & pivot
                if kept and not (terms - seen.keys()):
                    continue
                seen.update(terms)
                kept.append((i, value))
                selected.update(chunk)
                following = i + 1
                if following < chapters[parents[i]].end and following not in chunk:
                    detail = units[following]
                    if (detail.start - units[i].end <= 9 and connected(detail, units[i].terms, weights)
                            and not detail.question and (detail.fact or ACTION.search(detail.text))):
                        continuation = passage(units, following, chapters[parents[i]].start, chapters[parents[i]].end - 1)
                        expanded = selected_spans(units, selected | continuation, partitions)
                        if summation(expanded) <= maximum and len(expanded) <= spoken.MAX_SEGMENTS:
                            selected.update(continuation)
                if len(kept) >= 3:
                    break
            if not kept or (opening.question and spoken.WHY.search(opening.text) and not ending.reason and
                            not any(units[i].reason for i, _ in kept)):
                continue
            spans = selected_spans(units, selected, partitions)
            if len(spans) < 3 or summation(spans) < min(20, maximum * .35):
                continue
            title = spoken.title_text(opening.text)
            if title == "完整成片":
                continue
            # Require a complete opening and favor answers grounded in a wider source interval.
            score = (3.5 * opening.question + 2 * ending.statement + len(shared) * .37 + len(kept) * 1.8
                     + sum(value for _, value in kept) + 1.4 * (ending.end-opening.start) / duration
                     - .3 * (len(spans) - 3) - 1.5 * opening.start / max(start_limit, 1))
            if best is None or score > best[0]:
                markers = [(first, "hook" if opening.question else "context"),
                           *[(i, "explain") for i, _ in sorted(kept)], (final, "end")]
                best = score, spans, markers, title
    if best:
        _, spans, markers, title = best
        return build_result(units, chapters, spans, markers, duration, maximum, "mainline", title)
    return None
