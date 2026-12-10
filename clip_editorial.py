"""Recognize source-supported narrative structures beyond a single excerpt."""
from collections import Counter
import re

from clip_selection import phrases

VERSION = re.compile(r"(?<![A-Za-z0-9])([a-z]{2,8})\s*(\d{1,2})(?!\d)",re.I)
VERSION_YEAR = re.compile(r"(?<![A-Za-z0-9])([a-z]{2,8})\s*([1-9])([0-3]\d)年(?=先|后|在|就)",re.I)
DELAY = re.compile(r"为什么[^。！？]{0,18}?(?:等|隔了?)(\d{1,2})年[^。！？]{0,8}?(?:才|再)[^。！？]{0,12}[？?]")
RECURRING = re.compile(r"源源不断|持续.{0,12}(?:收入|大卖)|每年.{0,12}(?:收入|销量)")
ONLINE_START = re.compile(r"(?:推出|开启|上线).{0,9}(?:线上|在线|online)|(?:线上|在线|online).{0,6}(?:推出|开启|上线)",re.I)
PAYMENT = re.compile(r"内购|直接充钱|付费|购买|花钱|买这种卡|买这个.{0,5}卡")
PACKING_METRIC = re.compile(r"([1-9]\d{1,3})\s*个[^。！？]{0,10}(纸箱|箱子|包裹|行李箱)")
VERIFY = re.compile(r"验算|验证|验.{0,4}出")
PERSON = re.compile(r"([\u3400-\u9fff]{3})(?=(?:也|就|才)?(?:在)?(?:上台|上任|辞职))")


def card(start,end,label,value):
    return dict(start=round(start,3),end=round(end,3),label=label,value=value)


def word_moment(rows,line,pattern):
    """Prefer actual phrase times, with a bounded text-position estimate for SRT input."""
    for row in rows:
        if row["start"]+.003<line["start"] or row["end"]>line["end"]+.04:
            continue
        hit=pattern.search(row["text"])
        if not hit:
            continue
        return row["start"]+(row["end"]-row["start"])*hit.start()/max(1,len(row["text"]))
    return line["start"]


def episode_delay(lines, rows, duration, maximum, timed):
    """A release-gap question, the operating model, then evidence answering the same question."""
    for i,line in enumerate(lines[:-2]):
        gap=DELAY.search(line["text"])
        future=VERSION.search(line["text"][gap.start():]) if gap else None
        if not future:
            continue
        family,release=future.groups()
        same_family=re.compile(rf"{re.escape(family)}\s*{int(release)-1}(?!\d)",re.I)
        if int(release)<=1 or not any(same_family.search(p["text"]) for p in lines[max(0,i-5):i]):
            continue
        explain=next((j for j in range(max(0,i-28),i) if ONLINE_START.search(lines[j]["text"]) and
                      line["start"]-lines[j]["start"]<=240),None)
        if explain is None:
            continue
        eend=next((j for j in range(explain+1,min(i,explain+8))
                    if lines[j]["end"]-lines[explain]["start"]<=35 and RECURRING.search(lines[j]["text"]) and
                    PAYMENT.search("".join(x["text"] for x in lines[explain:j+1]))),None)
        finish=next((j for j in range(i+1,min(i+5,len(lines)))
                     if RECURRING.search("".join(x["text"] for x in lines[i+1:j+1])) and
                     (re.search(r"不急|不着急|没必要|才集中|才有",lines[j]["text"]) or j==i+3)),None)
        if eend is None or finish is None:
            continue
        earlier=next((k for k in range(explain) if same_family.search(lines[k]["text"]) and
                      re.search(r"(?:19|20)\d{2}年.{0,5}(?:发布|发行|上线)",lines[k]["text"])),None)
        if earlier is None:
            continue
        age=re.compile(rf"(?<!\d){re.escape(gap[1])}\s*年")
        lead=next((j for j in range(earlier+1,min(earlier+6,explain))
                   if age.search(lines[j]["text"]) and lines[j]["end"]-lines[earlier]["start"]<24),None)
        if lead is None:
            continue
        last=next((j for j in range(lead,min(lead+3,explain))
                   if lines[j]["text"].endswith(("？","?")) and lines[j]["end"]-lines[earlier]["start"]<=26),lead)
        # If the first mention is a split clause, carry it into the next complete sentence.
        if last==lead and lead+1<explain and lines[lead+1]["end"]-lines[earlier]["start"]<=26:
            last=lead+1
        segments=[
            timed(lines,earlier,last,duration,"hook","原片交代上一代和两代之间的等待时间"),
            timed(lines,explain,eend,duration,"explain","线上运营、付费方式和持续收入"),
            timed(lines,i,finish,duration,"end","回答为什么续作可以晚推出"),
        ]
        if not 25<=sum(s["end"]-s["start"] for s in segments)<=maximum:
            continue
        label=f"{family.upper()} {int(release)-1} 到 {family.upper()} {release}"
        point=word_moment(rows,lines[lead],age)
        title=f"{family.upper()} {int(release)-1} 为什么能撑 {gap[1]} 年？"
        return dict(title=title,hook=title,segments=segments,score=9.0,
                    facts=[card(point,min(point+5,segments[0]["end"]),label,f"{gap[1]} 年")],
                    reason="用原片的运营机制回答开场的等待时间")
    return None


def packing_explanation(lines, rows, duration, maximum, timed):
    for i,line in enumerate(lines[:-1]):
        quantity=PACKING_METRIC.search(line["text"])
        if not quantity or not re.search(r"装|塞",line["text"]):
            continue
        first=max(0,i-1)
        if VERIFY.search(line["text"]) and re.search(r"自己|从零|找",line["text"]):
            first=i
        if not VERIFY.search("".join(s["text"] for s in lines[first:i+1])):
            continue
        j=next((n for n in range(i+1,min(i+5,len(lines))) if VERIFY.search(lines[n]["text"]) and
                re.search(r"方案|答案",lines[n]["text"]) and re.search(r"给|递|图纸",lines[n]["text"])),None)
        if j is None:
            continue
        segment=timed(lines,first,j,duration,"explain","用同一个装箱例子解释寻找方案与验证方案")
        if not 12<=segment["end"]-segment["start"]<=maximum:
            continue
        point=word_moment(rows,line,PACKING_METRIC)
        title=f"{quantity[1]} 个{quantity[2]}，找方案和验方案差在哪？"
        return dict(title=title,hook=title,segments=[segment],score=8.7,
                    facts=[card(point,min(point+6,segment["end"]),"原片装箱例子",f"{quantity[1]} 个{quantity[2]}")],
                    reason="保留完整比喻和验算结论")
    return None


def derive(lines, rows, duration, maximum, timed):
    words=list(phrases(rows))
    return [x for x in (episode_delay(lines,words,duration,maximum,timed),
                         packing_explanation(lines,words,duration,maximum,timed)) if x]


def caption_edits(rows, segments):
    """Repair a rare near-match only if the same local title/name has clearer repeated evidence."""
    words=list(phrases(rows))
    joined="".join(row["text"] for row in words)
    names=Counter(PERSON.findall(joined))
    series=Counter((m[1].upper(),m[2]) for m in VERSION.finditer(joined))
    edits={}
    for row in words:
        if not any(s["start"]<=row["start"]<s["end"] and row["end"]<=s["end"]+.05 for s in segments):
            continue
        before=row["text"]
        text=before
        for name in PERSON.findall(text):
            if joined.count(name)>1:
                continue
            nearby="".join(r["text"] for r in words if abs(r["start"]-row["start"])<35)
            candidates=[n for n in names if n!=name and n[1:]==name[1:] and
                        nearby.count(n)>=2 and joined.count(n)>=2]
            if len(candidates)==1:
                text=text.replace(name,candidates[0])
        for match in VERSION.finditer(text):
            family,release=match[1].upper(),match[2]
            candidates=[stem for stem,n in series if n==release and series[(stem,n)]>=3 and
                        len(stem)==len(family)+1 and stem.startswith(family)]
            if len(candidates)==1 and series[(family,release)]==1:
                text=text.replace(match[0],f"{candidates[0]} {release}")
        for match in VERSION_YEAR.finditer(text):
            family,release,year=match.groups()
            if series[(family.upper(),release)]>=3:
                text=text.replace(match[0],f"{family.upper()} {release}。{year} 年")
        if text!=before:
            edits[f"{row['start']:.3f}"]=text
    return edits
