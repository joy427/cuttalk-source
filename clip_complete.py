"""Build one chronological, source-backed story from the transcript.

The plan preserves whole spoken units. A non-contiguous edit needs a
stand-alone entry and recurring topic terms, and never crosses a new topic.
"""

from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass
import math
import re
import unicodedata

from clip_model_selection import _timed_sentences


METHOD = "本地规则完整成片"
MAX_SEGMENTS = 6
DEPENDENT = re.compile(
    r"^(?:而且|另外|除此之外|还有|但[是如果他她这在仍不]|不过|然后|接着|与此同时|同时|并且|"
    r"其次|再(?:除|加|减|乘|把|将|算|看|换|做|对比|回到)|因为|所以|因此|由此|原因[就在是]|"
    r"换句话说|也就是说|比如|例如|"
    r"这(?:个呢|一些|些|两[个种条]|部分|意味着|解释了|说明了|是为啥)|那(?:两[个种条]|时候|些|段)|"
    r"[它他她](?:们|就|也|还|又|却)|第[二三四五六七八九十][步点招]|"
    r"(?:and|but|so|however|therefore|because|as a result|for example|also|it|they|he|she|"
    r"these|those|this means|which|to this|from (?=[$€£0-9]))\b)", re.I,
)
HARD_TOPIC = re.compile(
    r"^(?:接下来[，、, ]*(?:我们|我)?[要来]*(?:谈|聊|说|讲|看)(?:另一个|另外一个|不同的|第二个|下一个)|"
    r"再看另一个|换个话题|另一个问题|[下另]一个(?:话题|问题|案例)[是，：:]|"
    r"(?:最后再|另外再)(?:谈|说|讲)|下[一期次][^。！？?]{0,12}(?:再|将|接着)(?:讲|聊|说)|"
    r"(?:now|next),?\s+let[’']?s\s+(?:look at|talk about)\s+(?:another|a different)|"
    r"(?:next time|moving on to|on a different topic|a different question)\b)", re.I,
)
EXCLUDED = re.compile(r"^(?:欢迎(?:关注|订阅)|记得(?:关注|点赞|订阅)|本期赞助|优惠码|"
                      r"视频就到这里|感谢收看|(?:please )?subscribe\b|thanks for watching\b|"
                      r"this (?:video|episode) is sponsored\b)", re.I)
# A subtitle cue can wrap despite a punctuation mark assigned by ASR.
WRAP = re.compile(r"^(?:to this corner|all the way to|depending on|"
                  r"from (?:[$€£]?\d)|(?:africa|asia|europe) and (?:africa|asia|europe) and)\b", re.I)
INCOMPLETE_TAIL = re.compile(
    r"(?:[，、；：,;:]|(?:接下来|先卖个关子|下次再讲|后面再说|马上就|关键是|分别是|包括以下|"
    r"and then|coming up|next time|here is why|we'll see)(?:[。！.!])?)$", re.I,
)
QUALIFIER = re.compile(r"^(?:但(?:是|这|要|只|并)|不过|前提是|仅限|注意这里|需要说明|"
                       r"这里(?:还没|不包括|比较的是|指的是)|需要区分|可(?:是|不代表|就在)|虽然|尽管|"
                       r"(?:but|however|except|only if|with one exception|this does not mean)\b)", re.I)
CAUSE = re.compile(r"原因|因为|由于|导致|使得|才会|结果|所以|因此|说明|取决于|"
                   r"\b(?:because|as a result|therefore|hence|results? in|depends? on|that is why)\b", re.I)
CLOSE = re.compile(r"^(?:所以|因此|由此|这就是|最后[，、 ]*(?:得到|确认|可以|看)|总结|总之|"
                   r"归根结底|可见|原因是|算下来|平均(?:值|每)|"
                   r"(?:ultimately|in summary|in short|in conclusion|the result|that is why)\b)", re.I)
FACT = re.compile(r"(?<![A-Za-z0-9.])(?:[$€£]?\d+(?:[.,]\d+)*(?:\s*[%％])?)|百分之|个百分点|"
                  r"[零一二两三四五六七八九十百千万亿]+\s*(?:元|分钟|秒|天|年|公斤|家|种|次|台)|"
                  r"(?:不是|没有|仅限|至多|至少|不超过|未达到)|\b(?:no country|at least|at most|compared|difference)\b", re.I)
STEP = re.compile(r"^(?:第[一二三四五六七八九十]步|首先|其次|先[把将]|再[把将]|"
                  r"(?:first|second|third|start by|then|finally)\b)", re.I)
QUESTION = re.compile(r"[？?][”’」』）)]*$")
WHY = re.compile(r"为什么|为何|什么原因|怎么会|(?:^|\b)why\b", re.I)
QUESTION_INSIDE = re.compile(r"[？?]")
ANSWER_PROMISE = re.compile(r"下次|下期|下集|以后再说|稍后再说|敬请期待|next time|part two", re.I)
DECIMAL_BREAK = re.compile(r"\d[.]$")
FOCUS_FILLERS = re.compile(r"帮我|请问|请|找出|提到|关于|一段|的部分|的片段|怎么样|为什么|如何")
SENTENCE_BOUNDARY = re.compile(r"[。！？!?]+|\.(?=\s|$)")
SENTENCE_END = re.compile(r"[。！？!?\.][”’\"」』）)]*$")
ABBREVIATION = re.compile(r"(?:\b(?:Mr|Mrs|Ms|Dr|St|Jr|Sr|vs|etc)|\b[A-Z])\.$")
SUBTITLE_CONTINUATION = re.compile(r"^(?:[a-z]|[,，。?!]|的[是话]|的[一二三四五六七八九十]|了|着|及其)")
NON_DIALOGUE = re.compile(r"^\s*(?:\[[^\]]+\]|[（(][^）)]+[）)]|[♪♫ ]+)\s*$")
OPEN_ASK = re.compile(r"^(?:can you|could you|would you|what (?:is|are|has)|how (?:is|are|can|could|did|do)|"
                      r"why (?:is|are|can|could|did|do))\b", re.I)
HOST_CHANGE = re.compile(r"\b(?:oh (?:fantastic|excellent|great)|(?:excellent|great|okay)[, ]+thank you|"
                         r"next question|final question)\b", re.I)
BROKEN_EN = re.compile(r"\b(?:is|was|be|being) (?:a|an|the) (?:big|huge|large|different|new|small|major|very)"
                       r"[.?!]*$|\b(?:such as|in order to|what if|for example)\s*[.?!]*$", re.I)
BROKEN_CN = re.compile(r"(?:的|了[一二三四五六七八九十]|等|以及|那么|那个|这个|这一(?:制度|问题)就是|"
                       r"那就是|所谓[\u3400-\u9fff]{1,4}|他们是在)[。.！!]*$")
REFERENCE_START = re.compile(r"^(?:这(?:件事|一点|一刻|句话|种方式)[儿啊呢，, ]*|"
                             r"说到[这那][儿里]|(?:it|this|that) (?:was|is|has) (?:also|really|very|the same)\b)", re.I)
BROKEN_RESULT = re.compile(r"(?:的敏感|(?:主要|最直接)的原因[呢是]?[，, :：]*|"
                           r"所以说?|说到底|首先|可见|意思就是(?:说)?|也可以说是|才有了最近|"
                           r"(?:here is|the reason is|because of|and that|which is))\s*[。.！!]*$", re.I)
CONDITIONAL_TAIL = re.compile(r"(?:^(?:如果|一旦|当|除非)|^(?:说到底|注意)[，, ])[^。！？.!?]{1,85}(?:的时候|之后)[。.!]?$", re.I)
TURN_FILLER = re.compile(r"^(?:嗯+|啊+|好(?:了)?|你(?:们)?看(?:哈|呀|啊)?|听我说|你猜怎么着|"
                         r"take a look|you see|well|okay|all right)[。！？.!?，, ]*$", re.I)
BRIEF_PAUSE = .35
TITLE_PREFIX = re.compile(
    r"^(?:(?:this shows|this (?:chart|graph|video) (?:shows|explains)|"
    r"(?:today|now),? (?:we(?:'ll| will| are going to)|let[’']s) (?:look at|talk about|discuss))\s+|"
    r"(?:图中展示的是|这张图展示的是|今天我们来(?:看|聊|讲)|今天来(?:看|聊|讲))[：:,， ]*)", re.I,
)
CLAUSE_BREAK = re.compile(r"[，；;：]|(?<!\d),(?!\d)")
STOP_WORDS = set("""
a all an and are as at be been but by can come could did do does for from go had has have
he her here how i if in into is it its let me more most my no not now of on one only or
our out over say see she so than that the their them then there these they this those through
to too up us very was we well were what when where which who why will with would you your
therefore however because another such much really about each first other next last
""".split())
STOP_BIGRAMS = set("""
我们 你们 他们 她们 这个 那个 这些 那些 什么 怎么 为什么 么样 就是 也就 然后
所以 但是 如果 因为 很多 比较 的是 这一 那一 一个 两个 三个 的话 时候 可以
都是 还是 就会 没有 不是 时候 会有 时候 有个 这么 那么 这里 那里
""".split())


@dataclass(frozen=True)
class Part:
    index: int
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Unit:
    parts: tuple[Part, ...]
    start: float
    end: float
    text: str
    terms: frozenset[str]
    dependent: bool
    unfinished: bool
    question: bool
    reason: bool
    statement: bool
    fact: bool
    step: bool


def terms(text):
    value = unicodedata.normalize("NFKC", text).casefold()
    result = set()
    for part in re.findall(r"[a-z]{2,}|[\u3400-\u9fff]+", value):
        if part.isascii():
            if part not in STOP_WORDS:
                result.add(part.removesuffix("s") if len(part) >= 5 and part.endswith("s") else part)
        else:
            result.update(term for i in range(len(part) - 1)
                          if (term := part[i:i+2]) not in STOP_BIGRAMS)
    return frozenset(result)


def build_unit(parts):
    text = " ".join(part.text for part in parts)
    normalized = text.lstrip(" “‘\"'「『（(")
    # Keep pending conditions, questions and mid-enumeration next to their answers.
    ask = bool(QUESTION_INSIDE.search(normalized) or OPEN_ASK.match(normalized))
    trailing = bool(INCOMPLETE_TAIL.search(normalized) or QUESTION.search(normalized) or OPEN_ASK.match(normalized)
                    or BROKEN_CN.search(normalized) or BROKEN_EN.search(normalized)
                    or re.search(r"^(?:如果|只要|由于|although|if|unless)[^，,:：。!?]{1,90}[。.]?$",
                                 normalized, re.I))
    return Unit(tuple(parts), parts[0].start, max(p.end for p in parts), text, terms(text),
                bool(DEPENDENT.match(normalized)), trailing, ask,
                bool(CAUSE.search(normalized)), bool(CLOSE.match(normalized)),
                bool(FACT.search(normalized)), bool(STEP.match(normalized)))


def timed_units(rows, duration):
    pieces = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        start, end, text = row.get("start"), row.get("end"), row.get("text")
        if (type(start) not in (int, float) or type(end) not in (int, float)
                or not 0 <= start < end <= duration + .03 or not isinstance(text, str)):
            continue
        start, end = round(start, 3), round(min(end, duration), 3)
        text = " ".join(text.split())
        if not text or NON_DIALOGUE.fullmatch(text) or end <= start:
            continue
        turn_starts = [match.start() for match in HOST_CHANGE.finditer(text)
                       if QUESTION_INSIDE.search(text[match.start():match.start()+180])]
        aligned = _timed_sentences(text, start, end, row.get("tokens"), row.get("times"), extra_boundaries=turn_starts)
        pieces.extend(Part(index, a, b, value) for a, b, value in aligned if a < b and value)
    pieces.sort(key=lambda part: (part.start, part.end))
    units = []
    pending = []
    for part in pieces:
        previous = pending[-1] if pending else None
        if previous is not None:
            gap = part.start - previous.end
            wraps_sentence = (gap <= .22 and (ABBREVIATION.search(previous.text) or not SENTENCE_END.search(previous.text))
                              and (SUBTITLE_CONTINUATION.match(part.text) or ABBREVIATION.search(previous.text)))
            wraps_ask = (gap <= 4.5 and OPEN_ASK.match(pending[0].text) and not SENTENCE_END.search(previous.text)
                         and re.match(r"^[a-z]", part.text) is not None and not spoken_answer_start(part.text))
            wrap = (gap <= 1.2 and (WRAP.match(part.text)
                    or DECIMAL_BREAK.search(previous.text) and re.match(r"\d{1,2}\s*[%％]", part.text)
                    or re.search(r"[，、；：,;:]$", previous.text) or wraps_sentence)) or wraps_ask
            host_change = (HOST_CHANGE.match(part.text) and QUESTION_INSIDE.search(part.text))
            if (not wrap or host_change) and gap >= 0:
                units.append(build_unit(pending))
                pending = []
        pending.append(part)
    if pending:
        units.append(build_unit(pending))
    return units


def topic_regions(units):
    regions, pending = [], []
    for unit in units:
        if EXCLUDED.match(unit.text) or ANSWER_PROMISE.match(unit.text):
            if pending:
                regions.append(tuple(pending))
                pending = []
            continue
        explicit = HARD_TOPIC.match(unit.text)
        if pending and (explicit or
                (unit.start - pending[-1].end >= 6 and not unit.dependent
                 and not (unit.terms & (pending[-1].terms | pending[0].terms)))):
            regions.append(tuple(pending))
            pending = []
        pending.append(unit)
    if pending:
        regions.append(tuple(pending))
    return regions


def spoken_answer_start(text):
    return re.match(r"^(?:yes|no|well|i (?:think|believe|would)|we (?:did|have|believe)|so (?:the|we))\b", text, re.I)


def focus_relevance(key, words, text):
    if not key:
        return 0.0
    literal = " ".join(text.casefold().split())
    if key in literal:
        return 1.0
    query = terms(key)
    return len(query & words) / max(1, len(query))


def topical(unit, anchor, *, minimum=2):
    shared = len(unit.terms & anchor)
    return shared >= minimum or (len(unit.terms) <= 3 and shared == 1)


def spoken_boundary(units, i):
    """Unpunctuated ASR chunks need a pause before the next chunk."""
    unit = units[i]
    return (i + 1 == len(units) or bool(SENTENCE_END.search(unit.text))
            or units[i+1].start - unit.end >= BRIEF_PAUSE)


def closing_boundary(units, i):
    unit = units[i]
    if (unit.unfinished or TURN_FILLER.fullmatch(unit.text) or BROKEN_RESULT.search(unit.text) or CONDITIONAL_TAIL.search(unit.text)
            or not spoken_boundary(units, i)):
        return False
    return i + 1 == len(units) or not QUALIFIER.match(units[i+1].text)


def clean_entry(units, i):
    unit = units[i]
    return (not unit.dependent and not QUALIFIER.match(unit.text) and not REFERENCE_START.match(unit.text)
            and (i == 0 or (not units[i-1].unfinished and spoken_boundary(units, i-1))))


def retained_ending(units, run):
    """Keep adjacent unpunctuated source text together in the quoted ending evidence."""
    position = len(run) - 1
    while position and not spoken_boundary(units, run[position - 1]):
        position -= 1
    return build_unit([part for i in run[position:] for part in units[i].parts])


def title_text(text):
    # Lift an actual question or topic phrase. Keep both sides of a question
    # when they fit, and never split a number or remove its qualifier.
    phrases = []
    at = 0
    for match in SENTENCE_BOUNDARY.finditer(text):
        phrases.append(text[at:match.end()].strip())
        at = match.end()
    if at < len(text):
        phrases.append(text[at:].strip())
    if not phrases:
        return "完整成片"
    title = next((part for part in phrases[:2] if 8 <= len(part) <= 68
                  and QUESTION.search(part) and WHY.search(part) and not DEPENDENT.match(part)), phrases[0])
    prefix = TITLE_PREFIX.match(title)
    if prefix:
        topic = title[prefix.end():]
        clause = CLAUSE_BREAK.search(topic)
        if clause and 5 <= clause.start() <= 68 and not FACT.search(topic[:clause.start()]):
            topic = topic[:clause.start()]
        if 4 <= len(topic) <= 68:
            title = topic[:1].upper() + topic[1:]
    if len(title) > 68:
        lead = CLAUSE_BREAK.search(title)
        if (not QUESTION.search(title) and lead and 8 <= lead.start() <= 65
                and not FACT.search(title[:lead.start()])):
            title = title[:lead.start()]
        else:
            return "完整成片"
    return title.strip(" 。.") or "完整成片"


def compact_text(text, limit):
    if len(text) <= limit:
        return text
    line = text[:limit-1]
    protected = next((match for match in FACT.finditer(text) if match.start() < len(line) < match.end()), None)
    if protected is not None:
        line = line[:protected.start()]
    if not re.search(r"[\u3400-\u9fff]", line) and " " in line:
        line = line.rsplit(" ", 1)[0]
    return line.rstrip(" ，、,") + "…"


def short_label(text, role):
    title = title_text(text)
    limit = 24 if re.search(r"[\u3400-\u9fff]", title) else 42
    if len(title) > limit:
        # A thousands separator isn't a clause boundary, and a shortened numerical
        # clause may omit units or scope. Keep its exact quote under a generic label.
        split = CLAUSE_BREAK.search(title)
        if role != "hook" and split and 5 <= split.start() <= limit and not FACT.search(title[:split.start()]):
            return title[:split.start()]
        if FACT.search(title):
            return {"context": "原片背景", "hook": "原片问题", "explain": "原片证据", "end": "原片结论"}[role]
    return compact_text(title, limit)


def indices_to_spans(units, indices):
    runs = []
    for i in sorted(indices):
        if runs and i == runs[-1][-1] + 1:
            runs[-1].append(i)
        else:
            runs.append([i])
    return [(units[run[0]].start, max(units[i].end for i in run), run) for run in runs]


def run_length(units, selected):
    return round(sum(end - start for start, end, _ in indices_to_spans(units, selected)), 3)


def entry_context(units, i, first):
    """A dependent cue needs an unbroken path from its preceding open unit."""
    start = i
    while start > first and (units[start].dependent or QUALIFIER.match(units[start].text)
                             or units[start-1].unfinished):
        start -= 1
    return frozenset(range(start, i+1))


def tail_context(units, i, end):
    """Don't remove a following qualifier or leave a question dangling at the splice."""
    stop = i
    while stop < end and (units[stop].unfinished or QUALIFIER.match(units[stop+1].text)):
        stop += 1
    return frozenset(range(i, stop+1))


def compress(units, first, last, budget, anchor, weights):
    all_units = set(range(first, last+1))
    if run_length(units, all_units) <= budget:
        return all_units
    kept = set(tail_context(units, first, last) | entry_context(units, last, first))
    if run_length(units, kept) > budget:
        return None
    while len(kept) < len(all_units):
        present = set().union(*(units[i].terms for i in kept))
        options = []
        kept_cost = run_length(units, kept)
        for i in sorted(all_units - kept):
            unit = units[i]
            if not topical(unit, anchor) and i-1 not in kept and i+1 not in kept:
                continue
            chunk = entry_context(units, i, first) | tail_context(units, i, last)
            expanded = kept | chunk
            spans = indices_to_spans(units, expanded)
            cost = round(sum(end-start for start, end, _ in spans), 3)
            if len(spans) > MAX_SEGMENTS or cost > budget:
                continue
            if any(units[run[0]].dependent or QUALIFIER.match(units[run[0]].text)
                   for _, _, run in spans[1:]):
                continue
            novelty = sum(weights.get(t, 1.0) for t in unit.terms - present)
            relevant = len(unit.terms & anchor)
            adjacent = i-1 in kept or i+1 in kept
            gain = (min(5.0, novelty*.24) + min(4, relevant)*.40
                    + .85*unit.fact + 1.05*unit.reason + .65*unit.step + .45*adjacent)
            delta = max(0.2, cost - kept_cost)
            options.append((gain / math.sqrt(delta), -i, expanded))
        if not options:
            break
        kept = max(options, key=lambda option: option[:2])[2]
    return kept


def candidate(units, first, last, maximum, weights, key):
    opening, ending = units[first], units[last]
    if (not clean_entry(units, first) or opening.end-opening.start > maximum
            or not closing_boundary(units, last) or ANSWER_PROMISE.search(ending.text)):
        return None
    seed = opening.terms
    topic_window = set().union(*(item.terms for item in units[first:min(last+1, first+3)]))
    stable = topic_window & set().union(*(item.terms for item in units[max(first,last-3):last+1]))
    anchor = seed | stable | terms(key)
    selected = compress(units, first, last, maximum, anchor, weights)
    if selected is None:
        return None
    included = [units[i] for i in sorted(selected)]
    if len(included) > 1 and included[-1].question:
        # A cue may begin with a question and then explicitly answer it within the same cue.
        answer = CAUSE.search(included[-1].text)
        if not answer or answer.start() < included[-1].text.rfind("?") or answer.start() < included[-1].text.rfind("？"):
            return None
    chosen_terms = set().union(*(item.terms for item in included))
    relevant = focus_relevance(key, chosen_terms, " ".join(item.text for item in included))
    if key and relevant < .38:
        return None
    spans = indices_to_spans(units, selected)
    if any(end-start < .2 for start, end, _ in spans):
        return None
    if len(spans) > 1:
        # Every new stretch must advance the same subject and every seam keep closed context.
        if any(not clean_entry(units, run[0]) or not topical(units[run[0]], anchor) for _, _, run in spans[1:]):
            return None
        if any(not closing_boundary(units, run[-1]) for _, _, run in spans[:-1]):
            return None
    if opening.question:
        # A direct question needs the answer or a recorded result. Causal questions need a reason.
        why = WHY.search(opening.text)
        question_end = max(opening.text.rfind("？"), opening.text.rfind("?"))
        same_cue = opening.text[question_end+1:]
        answered = bool(CAUSE.search(same_cue) or (not why and FACT.search(same_cue)))
        if not answered:
            answer_terms = opening.terms | terms(key)
            for previous_item, item in zip(included, included[1:]):
                payoff = item.reason or item.statement or (not why and item.fact)
                anchored = topical(item, answer_terms)
                bridged = topical(previous_item, answer_terms) and topical(item, previous_item.terms)
                if payoff and (anchored or bridged):
                    answered = True
                    break
        if not answered:
            return None
    support = [i for i in sorted(selected) if i != first and
               (units[i].fact or units[i].reason or units[i].step or topical(units[i], seed))]
    tail = retained_ending(units, spans[-1][2])
    if tail.end - tail.start > 18:
        tail = ending
    tail_terms = tail.terms
    last_from_region = last == len(units)-1
    callback = bool(tail_terms & anchor) and tail.statement
    closes_topic = len(tail_terms & anchor) >= 2 and (tail.reason or last_from_region)
    includes_complete_explanation = bool(support and (callback or closes_topic))
    if first == last:
        contains_multiple = len(re.findall(r"[。！？!?]|[.](?=\s|$)", opening.text)) >= 2
        includes_complete_explanation = contains_multiple and opening.reason
    covered = len(selected) / len(units)
    specificity = min(5.0, sum(min(weights.get(t, 1.0), 3.0) for t in chosen_terms & anchor) / 12)
    intro_bonus = 1.3 if first == 0 else max(0.0, .8-first*.15)
    ending_bonus = 1.7 * callback + .9 * closes_topic + .7 * last_from_region
    facts = sum(item.fact for item in included)
    steps = sum(item.step for item in included)
    score = (7.0 * includes_complete_explanation + min(1.2, 2 * covered)
             + intro_bonus + ending_bonus + specificity + 2.6 * relevant
             + min(4, facts)*.28 + min(3, steps)*.30 - (len(spans)-1)*.56)
    return score, selected, includes_complete_explanation, support


def choose_story(regions, maximum, key, weights):
    choices = []
    for chapter_index, units in enumerate(regions):
        admissible = [i for i, unit in enumerate(units) if clean_entry(units, i) and unit.terms
                      and unit.end-unit.start <= maximum]
        if not admissible:
            continue
        # Prefer real openings, with several additional anchors when a long region is homogeneous.
        anchors = admissible[:4]
        if len(admissible) > 4:
            anchors.extend(sorted(admissible[4:], key=lambda i: (
                -(focus_relevance(key, units[i].terms, units[i].text) + .4 * units[i].question), i))[:6])
        ends = [unit.end for unit in units]
        natural = [i for i in range(len(units)) if closing_boundary(units, i)]
        for first in anchors:
            horizon = bisect_right(ends, units[first].start + maximum * 1.8 + .001)
            endings = [i for i in natural if first <= i < horizon]
            if not endings:
                continue
            contiguous = [i for i in endings if units[i].end-units[first].start <= maximum]
            endpoints = set(contiguous[:2] + contiguous[-5:] + endings[-2:])
            strong = sorted((i for i in endings if i != first and (units[i].statement or units[i].reason)),
                            key=lambda i: (-units[i].statement, -units[i].reason, i))
            endpoints.update(strong[:6])
            if not endpoints and not units[first].unfinished:
                endpoints.add(first)
            for last in sorted(endpoints):
                item = candidate(units, first, last, maximum, weights, key)
                if item is not None:
                    choices.append((*item, chapter_index, first, last))
    return max(choices, key=lambda c: (c[2], c[0], -c[-3], -c[-2])) if choices else None


def evidence(unit, role):
    return {"role": role, "start": unit.start, "end": unit.end, "quote": unit.text,
            "source_rows": [{"index": part.index, "start": part.start, "end": part.end,
                             "text": part.text} for part in unit.parts]}


def story_beats(trace, spans):
    beats = []
    for item in trace:
        offset = 0.0
        for left, right, _ in spans:
            if left <= item["start"] and item["end"] <= right + .001:
                beats.append({"role": item["role"], "label": short_label(item["quote"], item["role"]),
                              "start": item["start"], "end": item["end"],
                              "output_start": round(offset + item["start"]-left, 3),
                              "output_end": round(offset + item["end"]-left, 3),
                              "quote": item["quote"]})
                break
            offset += right-left
    return beats


def plan(rows, duration, maximum, *, focus="", report=None):
    if (type(duration) not in (float, int) or type(maximum) not in (float, int)
            or not math.isfinite(duration) or not math.isfinite(maximum)
            or duration <= 0 or not .2 <= maximum <= 180):
        raise ValueError("请设置不超过 180 秒的有效成片时长。")
    if not isinstance(focus, str):
        raise ValueError("主题关键词应为文字。")
    if not isinstance(rows, (list, tuple)):
        raise ValueError("请先导入有时间轴的逐字稿。")
    maximum = min(float(maximum), float(duration))
    key = " ".join(FOCUS_FILLERS.sub(" ", focus[:120]).casefold().split())
    if report:
        report("正在按原片时间轴识别主题、完整句和结论")
    units = timed_units(rows, duration)
    regions = topic_regions(units)
    if not regions:
        raise ValueError("原片还没有可用的逐字稿。请先转录或导入字幕。")
    from clip_procedure import plan as plan_procedure

    if procedure := plan_procedure(units, duration, maximum, key):
        return procedure
    if key and max(focus_relevance(key, set().union(*(u.terms for u in part)),
                                  " ".join(u.text for u in part)) for part in regions) < .38:
        raise ValueError("逐字稿中找不到这个主题。请换成原片实际提到的关键词。")
    frequencies = Counter(word for unit in units for word in unit.terms)
    weights = {term: 1 + math.log((len(units)+1)/(count+1)) for term, count in frequencies.items()}
    long_source = duration >= max(180, maximum * 1.75) and len(units) >= 10
    if long_source:
        from clip_longform import plan_focused, plan_mainline

        if report:
            report("从长片开场向后寻找同题论据和收束")
        long_cut = plan_focused(regions, duration, maximum, weights, key) if key else plan_mainline(regions, duration, maximum, weights)
        if long_cut:
            return long_cut
    result = choose_story(regions, maximum, key, weights)
    if result is None:
        raise ValueError("在当前时长内找不到能独立开场且完整结束的段落。请加长目标时长或指定更窄的主题。")
    score, selected, complete, proof, chapter_index, first, last = result
    chapter = regions[chapter_index]
    spans = indices_to_spans(chapter, selected)
    warnings = []
    if not complete:
        warnings.append("找到可独立剪出的段落，还未确认有完整的证据和结论。请核对原片。")
    if len(spans) > 1:
        warnings.append("本片含跨段剪接。请对照原片检查省略部分是否影响上下文。")
    if long_source and not key and complete:
        warnings.append("已保留可独立理解的一个主题。长片其余章节未纳入这条成片。")
    sections = []
    roles = ("context", "end")
    for n, (start, end, indices) in enumerate(spans):
        if len(spans) == 1:
            role = "hook" if chapter[first].question else "context"
        else:
            role = (("hook" if chapter[first].question else roles[0]) if n == 0 else
                    roles[1] if n == len(spans)-1 else "explain")
        if end-start < .2:
            raise ValueError("逐字稿的时间分辨率不足以安全裁切。")
        sections.append({"start": round(start, 3), "end": round(end, 3), "role": role,
                         "note": {"hook": "保留原片的问题与开场", "context": "保留主题及其原始语境", "end": "保留原片收束",
                                  "explain": "保留同一主题内的证据或步骤"}[role], "locked": False})
    proof_choice = sorted((i for i in proof if i != last),
                          key=lambda i: (-(chapter[i].fact+chapter[i].reason+chapter[i].step), i))[:3]
    trace = [evidence(chapter[first], "hook" if chapter[first].question else "context")]
    trace.extend(evidence(chapter[i], "explain") for i in sorted(proof_choice))
    if last != first:
        run = spans[-1][2]
        # Very noisy transcripts can have only one pause in a long paragraph. Keep the
        # terminal cue if a larger quote would repeat an earlier story beat.
        ending = retained_ending(chapter, run)
        if ending.start < trace[-1]["end"] or ending.end - ending.start > 18:
            ending = chapter[last]
        trace.append(evidence(ending, "end"))
    covered_chapters = []
    for j, region in enumerate(regions):
        if j != chapter_index and len(covered_chapters) >= 11:
            continue
        first_seen, last_seen = region[0].start, region[-1].end
        kept = sum(end-start for start, end, _ in spans) if j == chapter_index else 0.0
        covered_chapters.append({"start": first_seen, "end": last_seen,
                                 "title": short_label(region[0].text, "context"), "kept_seconds": round(kept, 3),
                                 "selected": j == chapter_index})
    title = title_text(chapter[first].text)
    coverage = {
        "complete": complete, "status": "complete" if complete else "review",
        "scope": "topic" if long_source or key else "story",
        "duration": run_length(chapter, selected), "budget": round(maximum, 3),
        "source_duration": duration, "topic": title, "chapter_count": len(regions),
        "included_units": len(selected), "topic_units": len(chapter),
        "topic_coverage": round(len(selected)/len(chapter), 4), "chapters": covered_chapters,
        "beats": story_beats(trace, spans),
    }
    if report:
        report(f"已找到同一主题的 {len(sections)} 个时段，保留原片顺序")
    return {"title": title, "hook": "", "segments": sections, "facts": [], "edits": {},
            "layout": "auto", "caption": "classic", "placement": "auto",
            "subtitle_mode": "auto", "method": METHOD, "score": round(score, 3),
            "evidence": trace, "coverage": coverage, "warnings": warnings,
            "takeaways": [entry for entry in trace if entry["role"] == "end" and complete]}
