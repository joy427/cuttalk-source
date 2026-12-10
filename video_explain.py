"""Suggest editable video explanation cards backed by timed transcript excerpts."""

from collections.abc import Mapping
from datetime import date
import hashlib
import json
from math import isfinite
import re


MAX_CARDS = 18
MAX_ITEMS = 4
MAX_CUE_TEXT = 600
MAX_ITEM_TEXT = 56
MAX_EVIDENCE_TEXT = 620
MAX_ADJACENT_GAP = .9
MAX_BLOCK_SECONDS = 16
TITLES = {
    "data": "原文数据",
    "flow": "步骤顺序",
    "timeline": "时间线索",
    "relationship": "原文关系",
    "space": "空间关系",
    "emotion": "情绪线索",
}

_SENTENCES = re.compile(r'(?<=[。！？!?；;])\s*|(?<=[。！？!?；;]["”’」』])\s*|(?<=\.)\s+')
_ENDS_SENTENCE = re.compile(r"[。！？!?；;.][”’」』\"]*$")
_FOLLOW_UP = re.compile(
    r"^(?:再(?!生|见|也)|随后|然后|接着|接下来|最后|其次|第[二三四五六七八九十2-9]步|"
    r"所以|因此|那么|否则|而是|但是|then\b|next\b|finally\b|"
    r"therefore\b|so\b|but\b|otherwise\b)", re.I,
)
_FLOW_START = re.compile(
    r"首先|第一步|(?<!祖)(?<!优)(?<!领)先(?!前|后|是|于|进)|\b(?:firstly|first step|first)\b", re.I,
)
_FLOW_NEXT = re.compile(
    r"再(?!次|也|生|见|版|现)|随后|然后|接着|接下来|最后|其次|第[二三四五六七八九十2-9]步|"
    r"\b(?:next|secondly|thirdly|then|finally|lastly)\b", re.I,
)

_ARABIC_NUMBER = r"(?<!\d)(?:\d{1,3}(?:[,，]\d{3})+|\d+)(?:[.．]\d+)?"
_HAN_NUMBER = r"[〇零一二两三四五六七八九十百千万亿壹贰叁肆伍陆柒捌玖拾佰仟点]+"
_HAN_UNIT = (
    r"百分(?:点)?|百分点|平方(?:米|千米|公里|英尺|码)|毫(?:克|升|米|秒)|英寸|英尺|厘米|米|"
    r"千米|公里|公斤|千克|克|吨|升|美元|欧元|人民币|元|万(?:元)?|亿(?:元)?|角|"
    r"岁|周岁|小时|分钟|秒|天|周|个月|年|倍|次|人|户|套|个房间|间(?:房|卧室|浴室|办公室)?|"
    r"个(?:房间|空间|字|镜头|方案|版本|样本|步骤)|层|分贝|帧|兆瓦|千瓦|瓦|伏|安培|℃|%|％"
)
_EN_WORD_NUMBER = (
    r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|"
    r"fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|"
    r"seventy|eighty|ninety|hundred|thousand|million|billion)"
)
_EN_UNIT = (
    r"percentage points?|percent|mm|cm|meters?|metres?|kilometers?|kilometres?|"
    r"sq\.?\s*ft\.?|square feet|square met(?:ers?|res?)|feet|foot|inches|inch|"
    r"kilograms?|kg|grams?|tons?|liters?|litres?|dollars?|euros?|yuan|"
    r"seconds?|minutes?|hours?|days?|weeks?|months?|years?(?: old)?|times?|"
    r"rooms?|bedrooms?|bathrooms?|stories|storeys|people|frames?|units?|fps|gb|gib|mb|mib"
)
_DATA = re.compile(
    rf"(?:{_ARABIC_NUMBER}|{_HAN_NUMBER})\s*(?:{_HAN_UNIT})"
    rf"|百分之(?:{_ARABIC_NUMBER}|{_HAN_NUMBER})"
    rf"|(?:¥|￥|\$|€|£)\s*{_ARABIC_NUMBER}(?!\d)"
    rf"|(?<![A-Za-z0-9])(?:{_ARABIC_NUMBER}|{_EN_WORD_NUMBER}(?:[- ](?:and |point )?{_EN_WORD_NUMBER}){{0,5}})"
    rf"\s*(?:{_EN_UNIT})\b", re.I,
)
_DATE = re.compile(
    r"(?<!\d)(?P<year>\d{4})(?:(?:-(?P<iso_month>\d{2})-(?P<iso_day>\d{2})(?!\d))|"
    r"(?:\s*年(?:\s*(?P<month>\d{1,2})\s*月(?:\s*(?P<day>\d{1,2})\s*[日号])?)?))"
    r"|(?<!\d)(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?![\d:])"
    r"|(?:凌晨|早上|上午|中午|下午|傍晚|晚上)\s*(?:[01]?\d|2[0-3]|[一二两三四五六七八九十]{1,3})\s*(?:点钟|点|时)"
    r"|去年|今年|明年|前年|后年|昨天|今天|明天|前天|后天|周[一二三四五六日天]|"
    r"星期[一二三四五六日天]|\b(?:yesterday|today|tomorrow|last year|next year|this year)\b", re.I,
)
_RELATION = re.compile(
    r"因为.+?(?:所以|因此|才|导致).+|由于.+?(?:因此|所以|导致).+"
    r"|如果.+?(?:那么|就|则).+|只要.+?就.+|只有.+?(?:才|才能).+|除非.+?否则.+|不是.+?而是.+"
    r"|[^。！？!?；;]+(?:导致|取决于|不同于|依赖于|是由于).+"
    r"|[^。！？!?；;]+[，,]\s*因为.+"
    r"|[^。！？!?；;]+[，,]\s*(?:所以|因此).+"
    r"|\b(?:if .+?(?:, then | then )|because .+?(?:, so |, therefore )).+"
    r"|[^.!?;]+?\s+(?:because|depends on|leads to|results in|rather than)\s+[^.!?;]+", re.I,
)
_BRIDGED_RELATION = re.compile(r"^(?:所以|因此|那么|否则|而是|therefore\b|otherwise\b|so\b|then\b)", re.I)
_EMPTY_RESULT = re.compile(r"(?:所以|因此|那么|否则|而是|导致|取决于|依赖于|because|depends on)[\s。…，,；;.!?！？—-]*$", re.I)
_SPACE = re.compile(
    r"[\w\u3400-\u9fff]{1,30}(?:在|位于|坐落于).{1,36}?(?:左侧|左边|右侧|右边|上方|下方|对面|旁边|里面|外面|中间|之间|前方|后方)"
    r"|(?:左侧|左边|左手边|右侧|右边|右手边|对面|旁边|中间|上方|下方)(?:是|有|放着|摆着|挂着|挨着).+"
    r"|(?:穿过|沿着|经过).{1,28}?(?:到达|可以到|可到|通往|走到|来到).+"
    r"|.{1,22}?(?:的|和|与).{1,18}?(?:左侧|左边|右侧|右边|对面|之间)(?:是|有|放着|摆着|挂着|相隔).+"
    r"|\b[\w'-]+(?:\s+[\w'-]+){0,6}\s+(?:is|are|sits?|stands?|lies?|located)\s+"
    r"(?:to the (?:left|right) of|on the (?:left|right) of|opposite|across from|next to|above|below|behind|in front of|between)\s+[\w'-]+"
    r"|\b(?:in the (?:left|right)(?:-hand)? (?:corner|side)(?: of)?|opposite|across from|next to)"
    r"\s+(?:[\w'-]+\s+){1,8}(?:is|are|stands?|sits?)\s+[\w'-]+"
    r"|\b(?:through|along)\s+(?:the\s+)?[\w'-]+(?:\s+[\w'-]+){0,7}?\s+(?:to|into)\s+[\w'-]+", re.I,
)
_EMOTION_WORD = r"开心|难过|伤心|失落|沮丧|生气|愤怒|焦虑|紧张|担心|害怕|激动|惊讶|高兴|烦躁|委屈|失望|难受|释然|轻松|兴奋|平静|无助|内疚"
_EMOTION = re.compile(
    rf"(?:我(?:们)?(?:的心情)?|他(?:们)?|她(?:们)?|这位[人观众主角]{{1,3}})"
    rf"\s*(?:现在|当时|真的|突然|其实|确实|完全|一直|并|就|也|从来|还|比较|不|没(?:有)?|有点|一点|挺|非常|很|感到|感觉|觉得|显得|十分|太|有些|特别|有一点|更|\s){{0,9}}"
    rf"(?:{_EMOTION_WORD})"
    r"|\b(?:i am|i['’]m|i was|i feel|i felt|i got|i (?:do not|did not|don['’]t|didn['’]t) feel|"
    r"we feel|we are|we were|he is|she is|they are)\s+"
    r"(?:(?:very|really|actually|quite|a bit|a little|kind of|so|not|never|rather|too|feeling)\s+){0,4}"
    r"(?:happy|sad|upset|angry|excited|nervous|worried|afraid|surprised|relieved|frustrated|anxious|calm|disappointed)\b"
    r"|[\[【（(]\s*(?:笑声|笑|叹气|抽泣|哭声|laughing|laughter|sighs?|crying)\s*[\]】）)]", re.I,
)
_ACTION_EMOTION = re.compile(
    rf'(?:^|(?<=[，,。！？!?；;：:]))\s*我(?:们)?(?P<action>[^，,。！？!?；;：:「」『』“”"\n]{{2,18}}?)'
    rf"(?:很|非常|十分|挺|真(?:的)?|有点|有些|感到|感觉|觉得)(?:{_EMOTION_WORD})",
)
_OTHER_SPEAKER = re.compile(r"没|不|未|别|说|问|告诉|提到|喊|写道|引用|转述|假装|猜|听说|他|她|您|你")
_REPORTED_EMOTION = re.compile(
    r"我|你|他|她|说|问|写道|告诉|引用|转述|听到|看到|\b(?:said|told|heard|saw|reported|claimed|asked)\b", re.I,
)
_CLAUSE_BREAK = re.compile(r"[，,。！？!?；;：:]")
_QUOTED = re.compile(r"""“[^”]*”|‘[^’]*’|「[^」]*」|『[^』]*』|"[^"]*"|(?<!\w)'[^'\n]+'(?!\w)""")
_HAN_DATES = re.compile(r"(?<!\d)\d{4}\s*年(?:\s*\d{1,2}\s*月(?:\s*\d{1,2}\s*[日号])?)?")
_GENERIC_PRESENT = re.compile(r"\b(?:world|society|market|people|life)\s+today\b", re.I)
_RANGE_VALUE = re.compile(r"从\s*[+-]?\d+(?:\.\d+)?\s*(?:升|涨|增|降|减)?到\s*[+-]?\d+(?:\.\d+)?")
_LABELED_VALUE = re.compile(
    rf"(?:预期寿命|销量|利润|价格|分数|得分|均值|平均值|中位数|总额|总数)"
    rf".{{0,20}}?(?:低于|高于|至少|至多|约为|超过|不到|少于|达到|等于|是|为)\s*{_ARABIC_NUMBER}"
    rf"|\b(?:life expectancy|profit margin|sales|price|score|average|median|total)\b"
    rf".{{0,30}}?\b(?:below|above|at least|at most|under|over|near|is|was|reaches?|equals?)\s+{_ARABIC_NUMBER}", re.I,
)
_DISPLAY_BREAK = re.compile(
    r'(?<=[，,、；;。！？!?])(?!\s*[\d"”’」』])|(?<=[，,、；;。！？!?]["”’」』])(?!\s*\d)'
    r"|(?=\s+(?:and|or|but|because|so|therefore|with|where|which|while|after|before|when|giving)\b)"
    r"|(?=(?:因为|所以|因此|而是|但是|并且|然后|其中|最后|接下来))", re.I,
)


def _time(value):
    return type(value) in (int, float) and 0 <= value <= 10**9 and isfinite(value)


def _valid_rows(rows, start, end):
    entries = {}
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        a, b, text = row.get("start"), row.get("end"), row.get("text")
        if not _time(a) or not _time(b) or a >= b:
            continue
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_CUE_TEXT:
            continue
        if any("\ud800" <= char <= "\udfff" for char in text):
            continue
        if (start is not None and a < start) or (end is not None and b > end):
            continue
        entries[a, b, text] = None
    return sorted(entries, key=lambda row: (row[0], row[1]))


def _clean(text):
    return " ".join(text.split())


def _readable_text(entries):
    text = ""
    for _, _, raw in entries:
        next_text = _clean(raw)
        between_english = text and text[-1].isascii() and text[-1].isalnum() and next_text[0].isascii() and next_text[0].isalnum()
        separates_sentences = text and text[-1] in ".!?;"
        text += (" " if between_english or separates_sentences else "") + next_text
    return text


def _blocks(rows):
    block = []
    size = 0
    for row in rows:
        if block:
            previous = block[-1]
            adjacent = -.25 <= row[0] - previous[1] <= MAX_ADJACENT_GAP
            follows = not _ENDS_SENTENCE.search(previous[2].rstrip()) or _FOLLOW_UP.search(row[2].lstrip())
            if (len(block) == 3 or row[1] - block[0][0] > MAX_BLOCK_SECONDS
                    or size + len(row[2]) + 1 > MAX_EVIDENCE_TEXT or not adjacent or not follows):
                yield block
                block = []
                size = 0
        block.append(row)
        size += len(row[2]) + 1
    if block:
        yield block


def _has_time(text):
    generic_present = [match.span() for match in _GENERIC_PRESENT.finditer(text)]
    for match in _DATE.finditer(text):
        if any(left <= match.start() < right for left, right in generic_present):
            continue
        year = match["year"]
        if year:
            month = match["month"] or match["iso_month"]
            day = match["day"] or match["iso_day"]
            try:
                date(int(year), int(month or 1), int(day or 1))
            except ValueError:
                continue
        return True
    return False


def _has_data(text):
    # A four-digit calendar label is evidence of timing, rather than a measured duration.
    stripped = _HAN_DATES.sub("", text)
    return bool(_DATA.search(stripped) or _RANGE_VALUE.search(stripped) or _LABELED_VALUE.search(stripped))


def _content(segment):
    return any(char.isalnum() for char in segment)


def _sentences(text):
    quoted = [match.span() for match in _QUOTED.finditer(text)]
    start = 0
    for separator in _SENTENCES.finditer(text):
        if any(a < separator.start() < b for a, b in quoted):
            continue
        if _content(line := text[start:separator.start()].strip()):
            yield line
        start = separator.end()
    if _content(line := text[start:].strip()):
        yield line


def _has_emotion(text):
    quoted = [match.span() for match in _QUOTED.finditer(text)]

    def outside_quotes(match):
        return not any(a <= match.start() < b for a, b in quoted)

    for match in _EMOTION.finditer(text):
        if outside_quotes(match):
            prefix = _CLAUSE_BREAK.split(text[:match.start()])[-1]
            if match[0][0] in "[【（(" or not _REPORTED_EMOTION.search(prefix):
                return True
    return any(not _OTHER_SPEAKER.search(match["action"])
               and outside_quotes(match)
               for match in _ACTION_EMOTION.finditer(text))


def _flow_items(text):
    first = _FLOW_START.search(text)
    if first is None:
        return []
    following = list(_FLOW_NEXT.finditer(text, first.end()))
    if not following:
        return []
    markers = [first, *following]
    if len(markers) > MAX_ITEMS:
        return []
    pieces = []
    for index, marker in enumerate(markers):
        stop = markers[index + 1].start() if index + 1 < len(markers) else len(text)
        if not _content(text[marker.end():stop]):
            return []
        begin = 0 if index == 0 else marker.start()
        pieces.append(text[begin:stop].strip())
    return pieces


def _items(text):
    sentences = list(_sentences(text))
    groups = {kind: [] for kind in TITLES}
    groups["flow"] = _flow_items(text)
    for line in sentences:
        if _has_time(line):
            groups["timeline"].append(line)
        if _has_data(line):
            groups["data"].append(line)
        if _RELATION.search(line) and not _EMPTY_RESULT.search(line):
            groups["relationship"].append(line)
        if _SPACE.search(line):
            groups["space"].append(line)
        if _has_emotion(line):
            groups["emotion"].append(line)
    for before, after in zip(sentences, sentences[1:]):
        follow = _BRIDGED_RELATION.match(after)
        if not follow or not _content(after[follow.end():]) or before in groups["relationship"]:
            continue
        pair = before + (" " if before[-1].isascii() else "") + after
        if _RELATION.search(pair) or follow[0].casefold() in ("所以", "因此", "therefore", "so"):
            groups["relationship"].append(pair)
    return groups


def _make_card(kind, items, source):
    shown = []
    for item in dict.fromkeys(items):
        while len(item) > MAX_ITEM_TEXT:
            breaks = [m.start() for m in _DISPLAY_BREAK.finditer(item)
                      if 3 <= m.start() <= MAX_ITEM_TEXT and _content(item[:m.start()])]
            if not breaks:
                return None
            split = max(breaks)
            shown.append(item[:split].rstrip())
            item = item[split:].lstrip()
        if not _content(item):
            return None
        shown.append(item)
    if not shown or len(shown) > MAX_ITEMS or source["end"] - source["start"] < .4:
        return None
    stamp = json.dumps([kind, source["start"], source["end"], source["text"]], ensure_ascii=True)
    return {
        "id": hashlib.sha256(stamp.encode("ascii")).hexdigest()[:20],
        "kind": kind,
        "title": TITLES[kind],
        "items": shown,
        "start": source["start"],
        "end": source["end"],
        "source": source.copy(),
    }


def suggest(rows, start=None, end=None):
    """Use original transcript text only, with exact source times and at most 18 cards."""
    for edge in (start, end):
        if edge is not None and not _time(edge):
            raise ValueError("请填写有效的原片时间。")
    if start is not None and end is not None and start >= end:
        raise ValueError("说明卡的起点须早于终点。")
    if not isinstance(rows, (list, tuple)):
        raise ValueError("说明卡需要带时间的字幕列表。")

    cards = []
    for block in _blocks(_valid_rows(rows, start, end)):
        text = _readable_text(block)
        source = {"start": block[0][0], "end": max(row[1] for row in block),
                  "text": "\n".join(row[2] for row in block)}
        for kind, items in _items(text).items():
            if card := _make_card(kind, items, source):
                cards.append(card)
                if len(cards) == MAX_CARDS:
                    return cards
    return cards
