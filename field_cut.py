"""Assemble a publishable sequence from a user's own video and its source captions."""

from dataclasses import dataclass
from difflib import SequenceMatcher
import re
import subprocess

import media
from clip_selection import phrases


PRESETS = {"property": "房源带看", "general": "日常讲解"}
ROOMS = (
    ("房源概况", r"户型|面积|租金|售价|挂牌价|卧室?\s*\d|\d\s*(?:室|居|平米|平方米|元|rmb\b)|\bsquare (?:feet|meters|metres)\b|\brent\b|\brmb\b|\b\d+ rooms\b"),
    ("入户动线", r"玄关|入户|进门|过道|门厅|\b(?:entrance|entryway|foyer|hallway|front door)\b"),
    ("客厅", r"客厅|起居室|\b(?:living room|sitting room|family room|parlor|parlour)\b"),
    ("餐厨", r"厨房|餐厅|岛台|灶台|\b(?:kitchen|dining room|pantry)\b"),
    ("卧室", r"卧室|主卧|次卧|客卧|\b(?:bedrooms?|guest rooms?|sleeping area)\b"),
    ("卫浴", r"卫生间|浴室|卫浴|洗手间|\b(?:bathrooms?|showers?)\b"),
    ("窗景与采光", r"阳台|采光|窗景|落地窗|朝南|朝北|\b(?:balcony|natural light|window view|facing south)\b"),
    ("周边配套", r"地铁|通勤|学区|车位|停车|花园|露台|\b(?:commute|metro|parking|garden|terrace)\b"),
)
ROOM_TERMS = [(label, re.compile(pattern, re.I)) for label, pattern in ROOMS]
INTRO = re.compile(r"带你看|这套房|今天.{0,8}看|我们来看看|看一套|今天.{0,12}(?:讲|分享|实测)|\b(?:today|welcome|this (?:house|apartment|property|home)|let's (?:look|tour)|walk you through)\b", re.I)
OUTRO = re.compile(r"总体来说|总的来说|总结一下|适合.{1,15}(?:住|选|居住)|如果你喜欢|希望.{0,10}有帮助|到这里|\b(?:overall|in short|that concludes|this concludes|to sum up|thank you for (?:watching|joining))\b", re.I)
FILLER = re.compile(r"一键三连|欢迎订阅|点赞关注|感谢赞助|点个关注|链接在简介|\b(?:sponsored by|like and subscribe|smash the like|link in the description)\b", re.I)
NON_SPEECH = re.compile(r"^\s*(?:\[[^\]]+\]|\([^()]+\)|（[^（）]+）|[♪♫ ]+)\s*$")
DEPENDENT = re.compile(r"^(?:另外|而且|并且|还有|但是|不过|所以说|其中|然后|第二是|最后是|and\b|but\b|also\b|which\b|because\b|as well\b)", re.I)
INCOMPLETE = re.compile(r"(?:接下来我们|后面再说|等下就知道|分别是|一共有|比如说|let's (?:see|start with)|such as|as follows)[。.!！\s]*$", re.I)
ABBREVIATION = re.compile(r"\b(?:mr|mrs|ms|dr|st|jr|sr|vs|etc)\.$", re.I)
STOP = re.compile(r"[。！？!?]+[”’\"）)]*|\.(?=\s|[”’\"）)]|$)[”’\"）)]*")
TOUR_PREVIEW = re.compile(r"^(?:接下来|待会儿|稍后|下面(?:我们|带你)|this tour (?:explores|will explore)|in this tour (?:we'll|we will))", re.I)
PROPERTY_HOOK = re.compile(
    r"(?P<degree>不到|不超过|超过|至少|大约|约|将近|接近|over\b|under\b|about\b|approximately\b|at least\b)?\s*"
    r"(?P<number>\d+(?:[,，]\d{3})*(?:\.\d+)?)\s*(?P<unit>平方米|平米|平方英尺|square feet|rooms\b)", re.I
)
HOOK_LABELS = {"over": "超过 ", "under": "不到 ", "about": "约 ", "approximately": "约 ", "at least": "至少 ",
               "square feet": "平方英尺", "rooms": "间房"}


@dataclass(frozen=True)
class Passage:
    start: float
    end: float
    text: str
    rooms: tuple[str, ...]
    first_split: tuple | None = None
    last_split: tuple | None = None

    @property
    def length(self):
        return self.end - self.start


def cue_fragments(cue):
    text = cue["text"].strip()
    bounds = [m.end() for m in STOP.finditer(text) if not ABBREVIATION.search(text[:m.end()])]
    if not bounds or bounds[-1] != len(text):
        bounds.append(len(text))
    last, at = 0, cue["start"]
    prior_hint = None
    for stop in bounds:
        if stop == len(text):
            until, hint = cue["end"], None
        else:
            until = cue["start"] + (cue["end"] - cue["start"]) * stop / len(text)
            hint = (cue["start"], cue["end"], text, stop)
            if cue.get("words"):
                offset = 0
                for word in cue["words"]:
                    offset += len(word["text"])
                    if offset >= stop:
                        until, hint = word["end"], None
                        break
        yield dict(start=at, end=until, text=text[last:stop].strip(), first_split=prior_hint, last_split=hint)
        last, at, prior_hint = stop, until, hint


def whole_thoughts(rows, duration):
    pending = []
    for cue in phrases(rows):
        if not cue["text"].strip() or NON_SPEECH.fullmatch(cue["text"]):
            continue
        if pending and cue["start"] - pending[-1]["end"] >= .65:
            yield make_passage(pending, duration)
            pending = []
        for fragment in cue_fragments(cue):
            if not fragment["text"]:
                continue
            pending.append(fragment)
            text = fragment["text"].rstrip(' ”’\"）)]')
            if text.endswith(("。", "！", "？", ".", "!", "?")) and not ABBREVIATION.search(text):
                yield make_passage(pending, duration)
                pending = []
    if pending:
        yield make_passage(pending, duration)


def make_passage(cues, duration):
    text = ""
    for cue in cues:
        part = cue["text"].strip()
        separator = " " if text and part and part[0].isascii() and part[0].isalnum() else ""
        text += separator + part
    return Passage(max(0, cues[0]["start"]), min(duration, max(cue["end"] for cue in cues)), text,
                   tuple(label for label, pattern in ROOM_TERMS if pattern.search(text)),
                   cues[0]["first_split"], cues[-1]["last_split"])


def normalize(text):
    return re.sub(r"[\W_]+", "", text.lower())[:260]


def room_score(passage, preset, focus, target):
    words = normalize(passage.text)
    focus_score = any(term in passage.text.casefold() for term in focus)
    strength = min(2.4, len(words) / max(5, passage.length) / 3)
    rooms = len(passage.rooms) if preset == "property" else 0
    specific = re.search(r"\d|左侧|右侧|朝向|where|made of|leads? to|opposite", passage.text, re.I)
    score = strength + min(3, rooms * 1.45) + bool(specific) * .85 + focus_score * 3
    score -= abs(passage.length - target) / max(target, 3) * .55
    if DEPENDENT.match(passage.text):
        score -= 2.5
    if INCOMPLETE.search(passage.text):
        score -= 3
    return score


def choose_passages(passages, duration, maximum, preset, focus):
    eligible = [p for p in passages if .85 <= p.length <= maximum - .4 and len(normalize(p.text)) >= 5
                and not FILLER.search(p.text)]
    if not eligible:
        return []
    intro_pool = [p for p in eligible if p.start < duration * .36 and not DEPENDENT.match(p.text)]
    opener = max(intro_pool or eligible[:max(1, len(eligible)//4)], key=lambda p:
                 room_score(p, preset, focus, 6) + bool(INTRO.search(p.text)) * 3.4
                 - p.start / duration * 3 - (p.length > maximum * .4) * 3)
    endings = [p for p in eligible if p.start >= max(opener.end, duration * .64) and p.length <= maximum * .34
               and not DEPENDENT.match(p.text) and not INCOMPLETE.search(p.text) and not p.text.endswith(("?", "？"))]
    endings.sort(key=lambda p: room_score(p, preset, focus, 6)
                 + bool(OUTRO.search(p.text)) * 3.7 + p.end / duration * 1.9, reverse=True)
    ending = endings[0] if endings and opener.length + endings[0].length + .5 <= maximum * .70 else None
    chosen = [opener] + ([ending] if ending else [])
    used = sum(p.length + .24 for p in chosen)
    while len(chosen) < 8 and used < maximum - 2:
        usable = []
        room_coverage = {room for p in chosen for room in p.rooms}
        for passage in eligible:
            if (passage.start < opener.end or (ending and passage.end > ending.start)
                    or used + passage.length + .24 > maximum
                    or any(p.start < passage.end and passage.start < p.end for p in chosen)):
                continue
            if DEPENDENT.match(passage.text) and not any(0 <= passage.start - p.end <= .55 for p in chosen):
                continue
            fresh_rooms = len(set(passage.rooms) - room_coverage) if preset == "property" else 0
            gap = min(abs(passage.start - p.start) for p in chosen) / duration
            score = room_score(passage, preset, focus, maximum / 6) + min(fresh_rooms, 2) * 1.9 + gap * 3
            usable.append((score, passage))
        # Compare the highest ranked passages first. Long sources don't need
        # quadratic text similarity against every lower-ranked alternative.
        chosen_text = [normalize(p.text) for p in chosen]
        next_passage = None
        for _, passage in sorted(usable, key=lambda pair: pair[0], reverse=True):
            key = normalize(passage.text)
            if all(SequenceMatcher(None, key, text, autojunk=False).ratio() <= .79 for text in chosen_text):
                next_passage = passage
                break
        if next_passage is None:
            break
        chosen.append(next_passage)
        used += next_passage.length + .24
    return sorted(chosen, key=lambda p: p.start)


def picture_ranges(path, duration, maximum):
    """Use detected camera cuts when no usable narration is available."""
    if duration <= maximum:
        return [(0, duration)]
    log = media.ff(["-loglevel", "info", "-i", path, "-an", "-vf",
                    "fps=4,scale=224:-2,select='gt(scene,0.25)',showinfo",
                    "-f", "null", "-"], timeout=900)
    boundaries = [0.0, *(float(t) for t in re.findall(r"pts_time:([\d.]+)", log) if 0 < float(t) < duration), duration]
    count = min(7, max(3, round(maximum / 8)))
    length = maximum / count
    result = []
    for index in range(count):
        start = index * duration / count
        end = (index + 1) * duration / count
        middle = (start + end) / 2
        parts = [(max(start, a), min(end, b)) for a, b in zip(boundaries, boundaries[1:])
                 if min(end, b) - max(start, a) >= .45]
        a, b = max(parts or [(start, end)], key=lambda shot: min(shot[1]-shot[0], length) - abs(sum(shot)/2-middle) * .15)
        span = min(length, b - a)
        left = max(a, min(b - span, middle - span / 2))
        result.append((left, left + span))
    return result


def source_hook(passages):
    for passage in passages[:2]:
        if passage.text.endswith(("?", "？")):
            continue
        for match in PROPERTY_HOOK.finditer(passage.text):
            before = passage.text[:match.start()].rstrip()
            if re.search(r"(?:more than|less than|no more than|only|up to|estimated at|not even|between|不止|没有|不满|最多)\s*$",
                         before, re.I):
                continue
            degree = (match["degree"] or "").lower()
            unit = match["unit"].lower()
            return f"{HOOK_LABELS.get(degree, degree)}{match['number']} {HOOK_LABELS.get(unit, unit)}"
    return ""


def chapter_name(passage, preset):
    if preset != "property" or not passage.rooms:
        return "实拍讲解"
    if re.match(r"^(?:there (?:are|is)\b|这套房(?:有|共有)|全屋(?:有|共))", passage.text, re.I):
        return "房源概况"
    primary = next((room for room in passage.rooms if room not in ("房源概况", "入户动线", "窗景与采光")), None)
    return primary or passage.rooms[-1]


def align_cut_points(path, picked, audio, report):
    hints = set(p.first_split for p in picked) | set(p.last_split for p in picked)
    hints.discard(None)
    aligned = {}
    reliable = True
    if hints:
        report("核对字幕行内的原声句界")
    for a, b, text, offset in sorted(hints):
        stamp = a + (b - a) * offset / len(text)
        try:
            if not audio or not media.MODEL_ROOT.joinpath("sensevoice-small-int8", "model.int8.onnx").is_file():
                raise ValueError("No local speech model or audio")
            from numpy import frombuffer
            from caption_alignment import recognition

            raw = subprocess.check_output(
                [media.FF, "-v", "error", "-ss", str(a), "-i", str(path), "-t", str(b-a),
                 "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                timeout=18, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if not raw:
                raise ValueError("Empty audio")
            seconds = float(recognition(text, frombuffer(raw, "<f4"), 16000)[offset])
            stamp = max(a + .03, min(b - .03, a + seconds))
        except (ValueError, OSError, RuntimeError, ImportError, subprocess.SubprocessError):
            reliable = False
        aligned[(a, b, text, offset)] = stamp
    return aligned, reliable


def split_captions(cues, boundaries):
    by_cue = {}
    for split in boundaries:
        by_cue.setdefault(split["cue"], []).append((split["offset"], split["time"]))
    for cue in cues:
        splits = by_cue.get(round(cue["start"], 3))
        if not splits or cue.get("words"):
            yield cue
            continue
        text = cue["text"].strip()
        at, beginning = cue["start"], 0
        for end, until in sorted([*splits, (len(text), cue["end"])]):
            if beginning < end <= len(text) and at < until <= cue["end"]:
                part = dict(start=at, end=until, text=text[beginning:end].strip())
                if cue.get("source_language"):
                    part["source_language"] = cue["source_language"]
                yield part
                at, beginning = until, end


def make_plan(path, duration, rows, preset, maximum, focus, report, *, audio=True):
    report("找开场、主体和收束原句")
    passages = list(whole_thoughts(rows, duration))
    machine_transcript = bool(rows) and all(row.get("tokens") for row in rows)
    if machine_transcript and sum(
            p.length for p in passages if len(normalize(p.text)) >= 5) < min(8, duration*.10):
        passages = []
    terms = tuple(term.casefold() for term in re.split(r"[，,、；;\s]+", focus) if term.strip())
    picked = choose_passages(passages, duration, maximum, preset, terms)
    if (machine_transcript and preset == "property" and len(picked) < 3 and
            sum(p.length for p in picked) < min(18,duration*.15) and not any(p.rooms for p in picked)):
        passages = picked = []
    warnings = []
    evidence = []
    chapters = []
    splits = {}
    if picked:
        splits, reliable = align_cut_points(path, picked, audio, report)
        ranges = [(splits.get(p.first_split,p.start), splits.get(p.last_split,p.end)) for p in picked]
        if any(b-a<.2 for a,b in ranges) or sum(b-a for a,b in ranges) > maximum or any(
                b > c for (_,b),(c,_) in zip(ranges,ranges[1:])):
            ranges = [(p.start,p.end) for p in picked]
            splits = {hint: point for p in picked for hint,point in ((p.first_split,p.start),(p.last_split,p.end)) if hint}
            reliable = False
        if not reliable:
            warnings.append("部分原句在字幕行中间断开，请试听标记的接缝。")
        names = [chapter_name(p, preset) for p in picked]
        evidence = [dict(start=round(begin, 3), end=round(end, 3), quote=p.text) for p,(begin,end) in zip(picked,ranges)]
        if len(picked) < 3:
            warnings.append("可独立使用的原句较少，建议检查开场和结尾是否交代完整。")
        if preset == "property" and not any(p.rooms for p in picked):
            warnings.append("转录中没有识别到明确的房间名，章节按原片顺序整理。")
        if TOUR_PREVIEW.search(picked[-1].text) or INCOMPLETE.search(picked[-1].text):
            warnings.append("结尾还在预告后面的内容，发布前请补一段实际展示或调整结尾。")
    else:
        if passages and duration > maximum:
            raise ValueError("没有找到可在目标片长内完整保留的原句。请增加目标时长或导入带标点的 SRT。")
        report("按实拍镜头安排顺序")
        ranges = picture_ranges(path, duration, maximum)
        names = ["实拍画面"] * len(ranges)
        warnings.append("可用解说不足，已按画面整理。请先确认片中信息和结尾。")

    segments = []
    for index, ((begin, end), label) in enumerate(zip(ranges, names)):
        position = "hook" if index == 0 else "end" if index == len(ranges) - 1 else "explain"
        if label in ("实拍讲解", "实拍画面") and len(ranges) > 1:
            label = {"hook": "开场", "explain": label, "end": "收束"}[position]
        chapters.append(dict(label=label, start=round(begin, 3), end=round(end, 3), role=position))
        if segments and 0 <= begin - segments[-1]["end"] <= .30 and picked and end - begin + sum(
                segment["end"] - segment["start"] for segment in segments) + begin - segments[-1]["end"] <= maximum:
            segments[-1]["end"] = round(end, 3)
        else:
            segments.append(dict(start=round(begin, 3), end=round(end, 3), role=position, note=label))
    unique = list(dict.fromkeys(name for name in names if name not in ("实拍讲解", "房源概况", "实拍画面")))
    title = focus or ("房源实拍" + (" · " + " / ".join(unique[:3]) if unique else "")
                      if preset == "property" else "实拍讲解")
    hook = focus or ((source_hook(picked) or "房源实拍") if preset == "property" else title)
    return dict(title=title[:90], hook=hook[:70], segments=segments,
                layout="property" if preset == "property" else "auto", caption="classic" if picked else "off", evidence=evidence,
                production=dict(preset=preset, chapters=chapters, warnings=warnings, source_duration=duration,
                                normalize_dialogue=bool(picked),
                                retained_duration=round(sum(s["end"] - s["start"] for s in segments), 3),
                                caption_boundaries=[dict(cue=round(a,3),offset=offset,time=round(at,3))
                                                    for (a, _, _, offset),at in splits.items()]))
