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
_HAN_DIGITS = "〇零一二两三四五六七八九壹贰叁肆伍陆柒捌玖"
_HAN_NUMBER = rf"[{_HAN_DIGITS}十百千万亿拾佰仟]+(?:[点點][{_HAN_DIGITS}]+)?"
_HAN_UNIT = (
    r"(?:个)?百分点|百分(?:点)?|平方(?:米|千米|公里|英尺|码)|毫(?:克|升|米|秒)|英寸|英尺|厘米|米|"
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

ITEM_DIVIDER = "｜"
_EN_NUMERIC = rf"\b{_EN_WORD_NUMBER}(?:[- ](?:(?:and|point) )?{_EN_WORD_NUMBER}){{0,5}}\b"
_NUMBER = rf"(?:[+−-]?{_ARABIC_NUMBER}|[负正]?{_HAN_NUMBER}|{_EN_NUMERIC})"
_UNIT = rf"(?:{_HAN_UNIT}|(?:{_EN_UNIT})\b)"
_AMOUNT = re.compile(
    rf"(?:(?P<currsign>[+−-])?(?P<currency>[¥￥$€£])\s*(?P<money>{_NUMBER})|"
    rf"百分之\s*(?P<percent>{_NUMBER})|(?P<number>{_NUMBER})\s*(?P<unit>{_UNIT}))", re.I,
)
_RANGE = re.compile(
    rf"(?:从|\bfrom\s+)(?P<c1>[¥￥$€£])?\s*(?P<p1>百分之)?(?P<a>{_NUMBER})\s*(?P<u1>{_UNIT})?"
    rf"\s*(?P<link>(?:上升|上涨|增加|降低|减少|下降|涨|增|降|减)?到|(?:all the way\s+)?to\b)\s*"
    rf"(?P<c2>[¥￥$€£])?\s*(?P<p2>百分之)?(?P<b>{_NUMBER})\s*(?P<u2>{_UNIT})?", re.I,
)
_RANGE_FOLLOW = re.compile(r"^\s*(?:all the way\s+to\b|to\s+[$¥€£]?\d|(?:上升|上涨|增加|降低|减少|下降|涨|增|降|减)?到\s*\d)", re.I)
_CHANGE_FOLLOW = re.compile(r"^(?:上升|上涨|增加|降低|减少|下降|升|涨|增|降|减)到|"
                            r"^(?:it\s+)?(?:fell|rose|grew|climbed|increased|dropped|decreased)\s+to\b", re.I)
_CHANGE_END = re.compile(r"(?:同比|环比)?(?:上涨|增加|下降|减少|增长|缩短|下滑|少了|多花了|新增)|"
                          r"\b(?:fell|dropped|rose|grew|increased|declined|decreased)(?: by)?\b", re.I)
_DELTA = re.compile(r"(?P<down>下降|下滑|降低|减少|缩短|少了|\b(?:fell|dropped|decreased|declined) by)"
                    r"|(?P<up>上涨|上升|提高|增加|增长|新增|多花了|\b(?:grew|rose|increased) by)", re.I)
_NUMERIC_CLAUSE = re.compile(r"[，,](?!\d{3}(?!\d))|[。；;！？!?]|(?<=\.)\s+(?=[A-Z])")
_DATES_ONLY = re.compile(r"(?<!\d)\d{4}(?:-\d\d-\d\d|年(?:\d{1,2}月(?:\d{1,2}[日号])?)?)")
_METRIC = re.compile(r"预期寿命|平均寿命|营业额|销售额|商品成本|毛利率|利润率|净利率|毛利润?|净利润?|利润|"
                     r"成交量|销量|销售量|客单价|平均值|中位数|总金额|总收入|收入|进货成本|成本|亏损|涨幅|增幅|降幅|工期|租期|账期|耗时|用时|时长|"
                     r"温度|速度|价格|得分|面积|净重|净含量|转化率|观看量|观看时长|市场份额|"
                     r"\b(?:life expectancy|lifespan|GDP per capita|gross profit margin|gross profit|profit margin|"
                     r"profit|revenue|sales|income|costs?|margin|average|median|population|temperature|duration|speed|price)\b", re.I)
_BARE_METRIC = re.compile(rf"(?:预期寿命|平均寿命|life expectancy|lifespan)\s*(?:为|是|低于|高于|"
                          rf"不低于|不高于|不到|超过|达到|below|above|under|over|of|is|was|at least|at most)\s*"
                          rf"(?P<number>{_NUMBER})(?![.．]\d|\d)", re.I)
_COMPARISON = re.compile(r"(?:不低于|不小于|至少|以上|没有超过|未超过|不超过|不高于|至多|最多|未达到|低于|少于|不到|"
                         r"高于|超过|多于|约为|大约|约|\b(?:not less than|no less than|not more than|"
                         r"no more than|at least|at most|below|under|less than|above|over|more than|about|"
                         r"around|approximately))\s*$", re.I)
_OPERATORS = {mark: sign for sign, marks in {
    "≥": ("不低于", "不小于", "至少", "以上", "not less than", "no less than", "at least"),
    "≤": ("不超过", "未超过", "没有超过", "不高于", "至多", "最多", "not more than", "no more than", "at most"),
    "<": ("未达到", "低于", "少于", "不到", "below", "under", "less than"),
    ">": ("高于", "超过", "多于", "above", "over", "more than"),
    "约": ("约为", "大约", "约", "about", "around", "approximately"),
}.items() for mark in marks}
_NEGATED_COUNTRY = re.compile(r"没有(?:一个|任何)?(?:国家|地区|样本)|"
                             r"\bno (?:country|countries|region|regions|sample|samples)\b", re.I)
_GROUP = re.compile(r"高收入|低收入|\bhigh(?:est)?[ -]income\b|\blow(?:est)?[ -]income\b", re.I)
_PER_CAPITA = re.compile(r"^\s*per person (?:and|per) year\b", re.I)
_PERIOD = re.compile(r"第(?P<ordinal>[一二两三四五六七八九十1-9]+)(?:个)?(?:月|季度|周|期)|上个月|本月|前一期|后一期")
_EXAMPLE_INTRO = re.compile(r"^(?:例如|比如|举例|假设|我们用|我们拿).{0,40}(?:算一遍|举个例子|来比较)")
_EPISODE_INTRO = re.compile(r"^(?:下一次|下次|下一期)(?:我们)?(?:再|将|会|来|继续)(?:讲|看|比较|聊|讨论|解释)")
_EXPLICIT_CAUSE = re.compile(r"^(?:原因(?:是|在于)|这是因为|正是因为|(?:this|that) is because\s+)(.+)$", re.I)
_RELATION_EDGE = (
    (r"^(?:因为|由于|because\s+)(.+?)[，,。.]?\s*(?:所以|因此|故|才|导致|\b(?:so|therefore)\b)\s*(.+)$", "原因", "结果", False),
    (r"^(.+?)[，,。.]\s*(?:所以|因此|\b(?:so|therefore)\b)\s*(.+)$", "原因", "结果", False),
    (r"^(.+?)[，,。.]?\s*(?:因为|是由于|\bbecause\b)\s*(.+)$", "原因", "结果", True),
    (r"^(.+?)(?:导致|带来|\b(?:leads to|results in)\b)\s*(.+)$", "原因", "结果", False),
    (r"^(.+?)(?:取决于|依赖于|\bdepends on\b)\s*(.+)$", "取决于", "结果", True),
    (r"^(?:如果|只要|\bif\s+)(.+?)[，,]\s*(?:(?:那么|则|\bthen\b)\s*)?(.+)$", "条件", "结果", False),
    (r"^(?:如果|只要|\bif\s+)(.+?)[，,]?\s*(?:那么|就|则|\bthen\b)\s*(.+)$", "条件", "结果", False),
    (r"^只有(.+?)[，,]?\s*(?:才|才能)\s*(.+)$", "必要条件", "结果", False),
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
        if text.endswith(".") and _RANGE_FOLLOW.match(next_text) and re.search(r"\bfrom\s+\d[\d.,]*\.$", text, re.I):
            text = text[:-1]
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
            following = row[2].lstrip()
            joins_range = bool(_RANGE_FOLLOW.match(following) and re.search(r"(?:\bfrom|从).+\d\.?$", previous[2], re.I))
            joins_change = bool(_CHANGE_FOLLOW.match(following) and _has_data(previous[2]))
            dates = _DATE.match(following)
            joins_timeline = bool(dates and _has_time(previous[2]) and _has_time(following))
            follows = (joins_range or joins_change or joins_timeline or not _ENDS_SENTENCE.search(previous[2].rstrip())
                       or _FOLLOW_UP.search(following))
            limit = 28 if joins_range or joins_timeline else MAX_BLOCK_SECONDS
            if (len(block) >= MAX_ITEMS or row[1] - block[0][0] > limit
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


def _quantity(raw):
    """Keep precision and written magnitudes. Leave ambiguous colloquial numbers alone."""
    raw = raw.strip().replace("．", ".").replace("，", ",")
    if raw.startswith("-"):
        raw = "−" + raw[1:]
    sign = "−" if raw.startswith("负") else ("+" if raw.startswith("正") else "")
    value = raw[1:] if sign else raw
    digits = {char: n for chars, n in zip(("〇零", "一壹", "二两贰", "三叁", "四肆", "五伍", "六陆", "七柒", "八捌", "九玖"), range(10)) for char in chars}
    if not re.fullmatch(_HAN_NUMBER, value):
        return raw
    whole, _, decimal = value.replace("點", "点").partition("点")
    if all(char in digits for char in whole):
        integral = "".join(str(digits[char]) for char in whole)
    else:
        # «一百二» may mean one hundred and twenty. It is safer to retain it verbatim.
        if re.search(rf"[百佰千仟万亿][{_HAN_DIGITS}]$", whole) and whole[-1] not in "零〇" and not re.search(r"[零〇].$", whole):
            return raw
        levels = {"十": 10, "拾": 10, "百": 100, "佰": 100, "千": 1000, "仟": 1000, "万": 10_000, "亿": 100_000_000}
        total, block, pending = 0, 0, None
        for char in whole:
            if char in digits:
                pending = digits[char]
            elif levels[char] < 10_000:
                block += (1 if pending is None else pending) * levels[char]
                pending = None
            else:
                block += pending or 0
                total = (total + block) * levels[char] if char == "亿" else total + block * levels[char]
                pending, block = None, 0
        integral = str(total + block + (pending or 0))
    fraction = "." + "".join(str(digits[char]) for char in decimal) if decimal else ""
    return sign + integral + fraction


def _value(number, unit=None, currency=None):
    unit = (unit or "").replace("％", "%").strip()
    if len(number) > 1 and number[-1] in "万亿" and unit in ("元", "美元", "欧元", "人民币"):
        number, unit = number[:-1], number[-1] + unit
    prefix = (currency or "").replace("￥", "¥")
    value = _quantity(number)
    if prefix and value[:1] in ("−", "+"):
        prefix, value = value[0] + prefix, value[1:]
    return prefix + value + (" " if unit[:1].isascii() and unit[:1].isalpha() else "") + unit


def _number_label(clause, pos, end, text):
    matches = list(_METRIC.finditer(clause, 0, pos))
    metric = matches[-1][0] if matches else ""
    if metric.casefold() in ("life expectancy", "lifespan", "平均寿命", "预期寿命"):
        if re.search(r"同(?:等|样)收入|\bsame income level\b", text, re.I):
            return "同等收入下预期寿命"
        group = list(_GROUP.finditer(text))
        if group and all(word[0][:1].lower() == group[0][0][:1].lower() for word in group):
            qualifier = "高收入组" if group[-1][0].lower().startswith(("h", "高")) else "低收入组"
            return qualifier + "预期寿命"
        return "预期寿命"
    if metric:
        return {"gdp per capita": "人均 GDP", "gross profit": "毛利", "gross profit margin": "毛利率",
                "revenue": "营业额", "profit margin": "利润率", "profit": "利润", "income": "收入"}.get(metric.casefold(), metric)
    after = clause[end:].strip()
    subject = re.match(r"(?:的)?([\u4e00-\u9fff]{1,12})(?=$|[。！？!?.，,])", after)
    if subject and not re.match(r"分别|增长|下降|左右|以上|以下|之间|提高|同比|环比", subject[1]):
        if subject[1] == "进货" and re.search(r"(?:花了?|多花了?)\s*$", clause[:pos]):
            return "进货成本"
        return subject[1]
    if change := _CHANGE_END.search(clause[:pos]):
        return change[0]
    return ""


def _measure_items(line):
    if _EPISODE_INTRO.match(line):
        return []
    items = []
    clauses = [clause.strip() for clause in _NUMERIC_CLAUSE.split(line) if clause.strip()]
    last_metric = ""
    for clause in clauses:
        # A calendar date should remain in timing cards, not turn into a measured duration.
        clause = _DATES_ONLY.sub("", clause)
        ranges = []
        for hit in _RANGE.finditer(clause):
            label = _number_label(clause, hit.start(), hit.end(), line)
            a, b, u1, u2, c1, c2 = (hit[key] for key in ("a", "b", "u1", "u2", "c1", "c2"))
            u1 = "%" if hit["p1"] else u1
            u2 = "%" if hit["p2"] else u2
            if not label and (c1 or c2) and _PER_CAPITA.match(clause[hit.end():]):
                label = "人均年金额"
            if not (u1 or u2 or c1 or c2 or label):
                continue
            if c1 or c2:
                left, right = _value(a, u1, c1 or c2), _value(b, u2, c2 or c1)
            else:
                if label.endswith("预期寿命"):
                    u1, u2 = ("岁" if unit and re.fullmatch(r"years?", unit, re.I) else unit for unit in (u1, u2))
                left, right = _value(a, u1 or u2), _value(b, u2 or u1)
            directional = (re.match(r"(?:上升|上涨|增加|降低|减少|下降|涨|增|降|减)", hit["link"])
                           or _CHANGE_END.search(clause[:hit.start()]))
            arrow = " → " if directional else "–"
            if arrow == "–" and not (c1 or c2) and (unit := u1 or u2) and (not u1 or not u2 or u1 == u2) and left.endswith(unit):
                left = left[:-len(unit)].rstrip()
            items.append(ITEM_DIVIDER.join((label or "原文范围", left + arrow + right)))
            ranges.append(hit.span())
            if _METRIC.search(label):
                last_metric = label
        measured = list(_AMOUNT.finditer(clause))
        amounts = [((match["currsign"] or "") + (match["money"] or match["percent"] or match["number"]),
                    "%" if match["percent"] else match["unit"], match["currency"], *match.span()) for match in measured]
        amounts.extend((match["number"], "岁", None, *match.span("number"))
                       for match in _BARE_METRIC.finditer(clause)
                       if not any(left <= match.start("number") < right for _, _, _, left, right in amounts))
        for number, unit, currency, left, right in sorted(amounts, key=lambda item: item[3]):
            if any(a < right and b > left for a, b in ranges):
                continue
            if clause[:left].endswith("第") or (unit in ("间", "周", "天", "月", "个月", "次") and _EXAMPLE_INTRO.match(line)):
                continue
            label = _number_label(clause, left, right, line) or "原文数据"
            context = clause[:left]
            mark = _COMPARISON.search(context)
            sign = _OPERATORS[mark[0].strip().casefold()] if mark else ""
            if sign in ("<", ">") and mark and _NEGATED_COUNTRY.search(context[:mark.start()]):
                sign = {"<": "≥", ">": "≤"}[sign]
            value = _value(number, unit, currency)
            delta = next((hit for hit in _DELTA.finditer(context)
                          if context[hit.end():].strip() in ("", "了", "约", "了约")), None)
            if delta and _CHANGE_END.fullmatch(label) and last_metric:
                label = last_metric
            if _METRIC.search(label):
                last_metric = label
            if not sign and delta and _METRIC.search(label) and not value.startswith(("−", "+", "负", "正")):
                label += "变化"
                sign = "−" if delta["down"] else "+"
            items.append(ITEM_DIVIDER.join((label, sign + value)))
    return items


def _period_measure(line, previous):
    periods = list(_PERIOD.finditer(line))
    if len(periods) != 2:
        return None
    first, second = periods
    if first["ordinal"] and second["ordinal"]:
        a, b = _quantity(first["ordinal"]), _quantity(second["ordinal"])
        if not (a.isdigit() and b.isdigit() and int(a) < int(b)):
            return None
    elif (first[0], second[0]) not in (("上个月", "本月"), ("前一期", "后一期")):
        return None

    entries = []
    for marker, end in zip(periods, (second.start(), len(line))):
        clause = _NUMERIC_CLAUSE.split(line[marker.end():end], maxsplit=1)[0]
        values = _measure_items(clause)
        if len(values) != 1:
            return None
        entries.append(values[0].split(ITEM_DIVIDER, 1))
    (label, left), (second_label, right) = entries
    if label == "原文数据":
        metrics = list(dict.fromkeys(_METRIC.findall(previous)))
        label = metrics[0] if len(metrics) == 1 else ""
    if not label or second_label not in (label, "原文数据") or not re.search(r"\d", left + right):
        return None
    # Period labels identify a comparison only if both readings use the same unit.
    commensurate = re.search(r"(?:元|%|岁|人|户|套|克|吨|升|天|秒|次|帧)$", left)
    if not commensurate or not right.endswith(commensurate[0]):
        return None
    return ITEM_DIVIDER.join((label, left + " → " + right)), second.start()


def _continued_measure(before, after):
    if not _CHANGE_FOLLOW.match(after):
        return None
    left, right = _measure_items(before), _measure_items(after)
    if len(left) != 1 or len(right) != 1:
        return None
    label, a = left[0].split(ITEM_DIVIDER, 1)
    next_label, b = right[0].split(ITEM_DIVIDER, 1)
    if label == "原文数据" or (next_label != "原文数据" and not _CHANGE_END.fullmatch(next_label)) or "→" in a or "→" in b:
        return None
    return left[0], right[0], ITEM_DIVIDER.join((label, a + " → " + b))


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
        pieces.append(text[marker.end():stop].strip(" ，,。.;；:："))
    return pieces


def _timeline_items(line):
    markers = [match for match in _DATE.finditer(line) if _has_time(match[0])]
    items = []
    for i, match in enumerate(markers):
        end = markers[i + 1].start() if i + 1 < len(markers) else len(line)
        label = match[0].strip()
        event = line[match.end():end].strip(" ，,。.;；:：")
        if not event and len(markers) == 1:
            event = line[:match.start()].strip(" ，,。.;；:：")
        if _content(event) and not _GENERIC_PRESENT.search(line):
            items.append(ITEM_DIVIDER.join((label, event)))
    return items


def _relationship_items(line):
    clean = line.strip(" ，,。.;；:：")
    for pattern, from_label, to_label, reverse in _RELATION_EDGE:
        hit = re.match(pattern, clean, re.I)
        if not hit:
            continue
        parts = [part.strip(" ，,。.;；:：") for part in hit.groups()]
        if reverse:
            parts.reverse()
        if all(_content(part) and len(part) <= MAX_ITEM_TEXT - len(label) - 1
               for part, label in zip(parts, (from_label, to_label))):
            return [ITEM_DIVIDER.join((label, part)) for label, part in zip((from_label, to_label), parts)]
    return []


def _items(text):
    sentences = list(_sentences(text))
    groups = {kind: [] for kind in TITLES}
    groups["flow"] = _flow_items(text)
    for index, line in enumerate(sentences):
        if _has_time(line):
            groups["timeline"].extend(_timeline_items(line) or [line])
        period = _period_measure(line, sentences[index - 1] if index else "")
        if period:
            merged, at = period
            tail = _NUMERIC_CLAUSE.split(line[at:], maxsplit=1)[1:]
            measures = [merged, *(_measure_items(tail[0]) if tail else [])]
        else:
            measures = _measure_items(line)
        if measures or _has_data(line):
            if not (not measures and (_EXAMPLE_INTRO.match(line) or _EPISODE_INTRO.match(line))):
                groups["data"].extend(measures or [line])
        if _RELATION.search(line) and not _EMPTY_RESULT.search(line):
            groups["relationship"].extend(_relationship_items(line) or [line])
        if _SPACE.search(line):
            groups["space"].append(line)
        if _has_emotion(line):
            groups["emotion"].append(line)
    for before, after in zip(sentences, sentences[1:]):
        if (bridge := _continued_measure(before, after)) and all(part in groups["data"] for part in bridge[:2]):
            index = groups["data"].index(bridge[0])
            groups["data"].remove(bridge[1])
            groups["data"][index] = bridge[2]
        follow = _BRIDGED_RELATION.match(after)
        if not follow or not _content(after[follow.end():]) or before in groups["relationship"]:
            continue
        pair = before + (" " if before[-1].isascii() else "") + after
        if _RELATION.search(pair) or follow[0].casefold() in ("所以", "因此", "therefore", "so"):
            groups["relationship"].extend(_relationship_items(pair) or [pair])
    return groups


def _make_card(kind, items, source):
    shown = []
    for item in dict.fromkeys(items):
        if ITEM_DIVIDER in item and len(item) > MAX_ITEM_TEXT:
            return None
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


def _linked_causes(rows):
    """Place an explicit continuation at the spoken cause, retaining the result's earlier evidence."""
    cards = {}
    for prior, current in zip(rows, rows[1:]):
        if not -.25 <= current[0] - prior[1] <= MAX_ADJACENT_GAP:
            continue
        first_line = next(_sentences(_clean(current[2])), "")
        if not (mention := _EXPLICIT_CAUSE.match(first_line)):
            continue
        outcomes = [item for item in _measure_items(prior[2]) if " → " in item]
        outcome = outcomes[0].replace(ITEM_DIVIDER, " ", 1) if len(outcomes) == 1 else ""
        cause = mention[1].strip(" ，,。.;；:：")
        evidence = prior[2] + "\n" + current[2]
        if not cause or not outcome or len(evidence) > MAX_EVIDENCE_TEXT:
            continue
        source = {"start": prior[0], "end": max(prior[1], current[1]), "text": evidence}
        items = [ITEM_DIVIDER.join(("原因", cause)), ITEM_DIVIDER.join(("结果", outcome))]
        if card := _make_card("relationship", items, source):
            cards[current] = dict(card, start=current[0], end=current[1])
    return cards


def suggest(rows, start=None, end=None, *, windows=None):
    """Use original transcript text only, with exact source times and at most 18 cards."""
    for edge in (start, end):
        if edge is not None and not _time(edge):
            raise ValueError("请填写有效的原片时间。")
    if start is not None and end is not None and start >= end:
        raise ValueError("说明卡的起点须早于终点。")
    if not isinstance(rows, (list, tuple)):
        raise ValueError("说明卡需要带时间的字幕列表。")

    if windows is not None and (not isinstance(windows, (list, tuple)) or any(
            not isinstance(window, (list, tuple)) or len(window) != 2
            or not _time(window[0]) or not _time(window[1]) or window[0] >= window[1] for window in windows)):
        raise ValueError("保留片段的原片时间无效。")

    cards, seen = [], set()
    for left, right in [(start, end)] if windows is None else sorted(windows):
        if windows is not None:
            left = max(left, start) if start is not None else left
            right = min(right, end) if end is not None else right
        selected = _valid_rows(rows, left, right)
        causes = _linked_causes(selected)
        for block in _blocks(selected):
            text = _readable_text(block)
            source = {"start": block[0][0], "end": max(row[1] for row in block),
                      "text": "\n".join(row[2] for row in block)}
            candidates = [causes[row] for row in block if row in causes]
            for kind, items in _items(text).items():
                if card := _make_card(kind, items, source):
                    candidates.append(card)
            for card in candidates:
                if card["id"] not in seen:
                    seen.add(card["id"])
                    cards.append(card)
                    if len(cards) == MAX_CARDS:
                        return cards
    return cards
