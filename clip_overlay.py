"""Readable portrait captions and an opening card placed around the important picture."""
from bisect import bisect_right
from itertools import accumulate
import json
import shutil
import subprocess

import numpy as np
from PIL import Image, ImageDraw
import re

from clip_editorial import PERSON, VERSION
import media
from portrait import WIDTH, HEIGHT,cv2,font,paired_caption,wrap

HOOK_SECONDS=2.7
CAPTION_SIZE=43
CAPTION_WIDTH=555
CAPTION_X=348

CAPTION_Y={"track":1012,"vertical":1012,"split":640,"screen":634,
           "chart":978,"general":987,"action":994,"fact":1082,"property":965}
SPEECH_CLEARANCE=112
FACT_ROWS=(110,275)
CHAPTER_ROWS=(182,258)
FACT_LAYOUTS={"chart","general","action","fact"}
NUMBER_UNIT=re.compile(
    r"(?:[$¥€£]\s*)?(?:\d{1,3}(?:[,，]\d{3})+|\d+)(?:\.\d+)?"
    r"(?:\s*(?:%|％|万亿美元|亿美元|亿元|万元|万|年期|年|天|个))?"
)


def ass_time(sec):
    n=round(100*sec)
    return f"{n//360000}:{n//6000%60:02}:{n//100%60:02}.{n%100:02}"


def clean(text):
    return text.replace("\\","＼").replace("{","｛").replace("}","｝").replace("\n"," ")


def continued(left,right):
    if re.search(r"\d\.$",left) and re.match(r"\d",right):
        return True
    if re.search(r"\d[,，]$",left) and re.match(r"\d",right):
        return True
    if re.search(r"\d(?:\.\d+)?$",left) and re.match(r"[%％]|年期|年|万亿|亿|天",right):
        return True
    return bool(re.search(r"[A-Za-z0-9]$",left) and re.match(r"[A-Za-z0-9]",right))


def text_breaks(texts):
    """Use the installed Unicode word segmenter for Chinese when available."""
    node=shutil.which("node")
    if not node or not texts:
        return [None]*len(texts)
    script=(
        "const seg=new Intl.Segmenter('zh',{granularity:'word'});"
        "const texts=JSON.parse(require('node:fs').readFileSync(0,'utf8'));"
        "console.log(JSON.stringify(texts.map(t=>{let n=0;"
        "return Array.from(seg.segment(t),v=>n+=Array.from(v.segment).length)})));"
    )
    try:
        r=subprocess.run([node,"-e",script],input=json.dumps(texts,ensure_ascii=False),encoding="utf8",
                         capture_output=True,check=True,timeout=7,
                         creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        return [set(values) for values in json.loads(r.stdout)]
    except (OSError,ValueError,subprocess.SubprocessError):
        return [None]*len(texts)


def protect_words(words):
    if not words:
        return words
    text="".join(w["text"] for w in words)
    sealed=set()
    for pattern in (PERSON,VERSION,NUMBER_UNIT):
        for hit in pattern.finditer(text):
            sealed.update(range(hit.start()+1,hit.end()))
    result=[]
    offset=0
    for word in words:
        if result and offset in sealed:
            result[-1]["text"]+=word["text"]
        else:
            result.append(dict(word))
        offset+=len(word["text"])
    return result


def cue_groups(words,face,boundaries):
    """Prefer a punctuation break when the next word would overflow a line."""
    offsets=list(accumulate(len(w["text"]) for w in words))
    first=0
    while first<len(words):
        end=first+1
        while end<len(words):
            label="".join(w["text"] for w in words[first:end+1]).strip()
            if face.getlength(label)>CAPTION_WIDTH or words[end]["start"]-words[first]["start"]>2.5:
                break
            end+=1
        if end<len(words):
            breaks=[i+1 for i in range(first,end) if i+1-first>=max(3,(end-first)*.57)
                    and words[i]["text"].endswith(("，","、","。","！","？","；",",","!","?"))]
            if breaks:
                end=breaks[-1]
            elif boundaries:
                choices=[i+1 for i in range(first,end) if offsets[i] in boundaries and i+1-first>=max(2,(end-first)*.66)]
                if choices:
                    end=choices[-1]
        yield words[first:end],end
        first=end


def caption_blocks(cues):
    face=font(CAPTION_SIZE,True)
    ordered=[]
    for cue in sorted(cues,key=lambda r:r["start"]):
        previous=ordered[-1] if ordered else None
        words=cue.get("words") or []
        if previous and not (previous.get("translation") or cue.get("translation")) and previous.get("words") and words and cue.get("segment")==previous.get("segment") and \
                cue["start"]-previous["end"]<.24 and continued(previous["words"][-1]["text"],words[0]["text"]):
            previous["end"]=cue["end"]
            previous["text"]+=cue["text"]
            previous["words"]+=words
        else:
            ordered.append(dict(cue,words=words.copy()))
    texts=["".join(w["text"] for w in cue["words"]) or cue["text"] for cue in ordered]
    for index,(cue,boundaries) in enumerate(zip(ordered,text_breaks(texts))):
        begin=cue["start"]
        end=min(cue["end"],ordered[index+1]["start"] if index+1<len(ordered) else cue["end"])
        if end-begin<.025:
            continue
        if cue.get("translation"):
            yield dict(start=begin,end=end,text=cue["text"],translation=cue["translation"],
                       display_languages=cue.get("display_languages"))
            continue
        words=[]
        for word in cue["words"]:
            if word["start"]>=end:
                break
            tail=word["text"]
            if words and (continued(words[-1]["text"],tail) or
                          re.search(r"\d",words[-1]["text"]) and words[-1]["text"].endswith("年") and tail.startswith("期")):
                words[-1]["text"]+=word["text"]
            else:
                words.append(dict(word))
        words=protect_words(words)
        if not words or any(face.getlength(w["text"])>CAPTION_WIDTH for w in words):
            label=cue["text"]
            if boundaries and not words:
                cuts=[0,*sorted(boundaries)]
                tokens=[dict(start=begin+(end-begin)*a/max(1,len(label)),text=label[a:b])
                        for a,b in zip(cuts,cuts[1:])]
                lines=["".join(w["text"] for w in group).strip()
                       for group,_ in cue_groups(protect_words(tokens),face,boundaries)]
            else:
                lines=wrap(label,CAPTION_SIZE,CAPTION_WIDTH)
            weights=[len(line) for line in lines]
            elapsed=begin
            for line,n in zip(lines,weights):
                stop=elapsed+(end-begin)*n/sum(weights)
                yield dict(start=elapsed,end=stop,text=line)
                elapsed=stop
            continue
        for group,stop in cue_groups(words,face,boundaries):
            yield dict(start=max(begin,group[0]["start"]),end=words[stop]["start"] if stop<len(words) else end,
                       text="".join(v["text"] for v in group).strip(),words=group)


def write(folder,cues,style,ranges,facts=(),chapters=(),*,caption_y=None,aligned_tracks=False):
    positions = CAPTION_Y if caption_y is None else caption_y
    blocks=list(caption_blocks(cues)) if style!="off" else []
    media.srt_out(blocks,folder/"captions.srt")
    tracks = {"zh": [], "en": []}
    paired = False
    if aligned_tracks and blocks:
        ordered = sorted(cues, key=lambda cue: cue["start"])
        for index, cue in enumerate(ordered):
            end = min(cue["end"], ordered[index+1]["start"]) if index+1 < len(ordered) else cue["end"]
            if end - cue["start"] >= .025:
                for language, value in cue.get("subtitle_tracks", {}).items():
                    tracks[language].append(dict(start=cue["start"], end=end, text=value))
    else:
        for block in blocks:
            text, translation = block["text"], block.get("translation", "")
            source, target = block.get("display_languages") or (
                media.subtitle_language(text), media.subtitle_language(translation))
            if source:
                tracks[source].append(dict(start=block["start"], end=block["end"], text=text))
            if target and target != source:
                tracks[target].append(dict(start=block["start"], end=block["end"], text=translation))
                paired = paired or source is not None
    subtitle_files = {}
    if paired or aligned_tracks:
        for language, track in tracks.items():
            if not track:
                continue
            name = f"captions.{language}.srt"
            media.srt_out(track, folder/name)
            subtitle_files[language] = name
    header=f"""[Script Info]
ScriptType: v4.00+
PlayResX: {WIDTH}
PlayResY: {HEIGHT}
WrapStyle: 2
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Speech,Microsoft YaHei,{CAPTION_SIZE},&H00FFFFFF,&H00FFFFFF,&H00141414,&H80141414,-1,0,0,0,100,100,0,0,1,3,1,5,42,54,0,1
Style: FactLabel,Microsoft YaHei,30,&H00FFFFFF,&H00FFFFFF,&H00302820,&H80302820,-1,0,0,0,100,100,0,0,1,3,1,5,32,32,0,1
Style: FactValue,Microsoft YaHei,63,&H005CEAFC,&H005CEAFC,&H00302820,&H80302820,-1,0,0,0,100,100,0,0,1,4,1,5,32,32,0,1
Style: Chapter,Microsoft YaHei,46,&H00DAF8EE,&H00DAF8EE,&H00302820,&H00302820,-1,0,0,0,100,100,0,0,1,2,0,5,32,32,0,1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
    starts=[a for a,_,_ in ranges]
    with (folder/"caption.ass").open("w",encoding="utf-8-sig") as file:
        file.write(header)
        for chapter in chapters:
            mark = r"{\an5\pos(360,220)}"
            file.write(f"Dialogue: 1,{ass_time(chapter['start'])},{ass_time(chapter['end'])},Chapter,,0,0,0,,{mark}{clean(chapter['label'])}\n")
        for fact in facts:
            for face,y,text,scale in (("FactLabel",148,fact["label"],30),("FactValue",223,fact["value"],63)):
                while scale>14 and font(scale,True).getlength(text)>618:
                    scale-=1
                mark=r"{\an5\pos("+f"360,{y}"+r")\fs"+str(scale)+"}"
                file.write(f"Dialogue: 1,{ass_time(fact['start'])},{ass_time(fact['end'])},{face},,0,0,0,,{mark}{clean(text)}\n")
        for b in blocks:
            words=b.get("words",[]) if style=="highlight" else []
            if b.get("translation"):
                spans=[(b["start"],b["end"],paired_caption(b["text"],b["translation"],CAPTION_WIDTH))]
            elif not words:
                spans=[(b["start"],b["end"],clean(b["text"]))]
            else:
                spans=[]
                if b["start"]<words[0]["start"]:
                    spans.append((b["start"],words[0]["start"],clean(b["text"])))
                for i,w in enumerate(words):
                    end=words[i+1]["start"] if i+1<len(words) else b["end"]
                    # Explicit colour per displayed word. Previous words return to white.
                    line="".join(r"{\1c&H46EFFF&}"+clean(x["text"])+r"{\1c&HFFFFFF&}"
                                 if j==i else clean(x["text"]) for j,x in enumerate(words)).strip()
                    spans.append((w["start"],end,line))
            for begin,end,line in spans:
                i=max(0,bisect_right(starts,begin)-1)
                for a,z,mode in ranges[i:]:
                    if a>=end:
                        break
                    t0,t1=max(a,begin),min(z,end)
                    if round(t1*100)<=round(t0*100):
                        continue
                    anchor = fr"{{\an5\pos({CAPTION_X},{positions[mode]})}}"
                    file.write(f"Dialogue: 0,{ass_time(t0)},{ass_time(t1)},Speech,,0,0,0,,{anchor}{line}\n")
    return len(blocks), subtitle_files


def hook_card(text,size,*,editorial=False):
    face=font(size,True)
    lines=wrap(text,size,526)
    if len(lines)==2:
        breaks=range(1,len(text))
        pairs=[(text[:i].strip(),text[i:].strip()) for i in breaks
               if not (text[i-1].isascii() and text[i-1].isalnum() and text[i].isascii() and text[i].isalnum())
               and text[i] not in "，、。？！：；,!?."]
        pairs=[(a,b) for a,b in pairs if a and b and max(face.getlength(a),face.getlength(b))<=526]
        if pairs:
            lines=min(pairs,key=lambda ab:abs(face.getlength(ab[0])-face.getlength(ab[1]))
                      -(65 if re.search(r"[，、。？！：；,!?]$",ab[0]) else 0))
    gap=size+10
    w=round(max(face.getlength(s) for s in lines))+52
    h=gap*len(lines)+28
    im=Image.new("RGBA",(w,h))
    g=ImageDraw.Draw(im)
    background, text_color, mark = ((22,35,33,255), (247,250,231,255), (216,242,124,255)) if editorial else (
        (255,249,232,255), (29,39,34,255), (245,185,87,255))
    g.rounded_rectangle((0,0,w-1,h-1),radius=11 if editorial else 15,fill=background,outline=mark if editorial else (51,47,36,40),width=1)
    g.rounded_rectangle((12,15,17,h-16),radius=2,fill=mark)
    for i,line in enumerate(lines):
        g.text((w/2+3,14+gap*i+gap/2),line,fill=text_color,font=face,anchor="mm")
    return np.asarray(im)


def intersects(a,b):
    return max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))


def protected_boxes(mode,faces,caption,*,bilingual=False,caption_y=None):
    zones=[]
    # Protect the measured heads in the rendered coordinate space.
    for x,y,h,_ in faces[:3]:
        face_x=max(.065,h*.56)
        zones.append((4,(WIDTH*(x-face_x),HEIGHT*(y-h*.58),WIDTH*(x+face_x),HEIGHT*(y+h*.57))))
    if mode=="chart":
        zones.append((4,(0,200,WIDTH,852)))
    elif mode=="property":
        zones.append((6,(0,277,WIDTH,874)))
    elif mode=="screen":
        zones.extend(((4,(0,111,WIDTH,621)),(1.8,(92,681,628,1041))))
    elif mode in ("action","general"):
        zones.append((2,(40,360,680,827)))
    if caption:
        y=(CAPTION_Y if caption_y is None else caption_y)[mode]
        height = 80 if bilingual else 36
        zones.append((6,(54,y-height,662,y+height)))
    return zones


def place_hook(text,placement,protected,*,editorial=False):
    preferred=830 if placement=="lower" else 98
    best=None
    for size in (47,42,37,32):
        tile=hook_card(text,size,editorial=editorial)
        h,w=tile.shape[:2]
        x=(WIDTH-w)//2-7
        for y in range(60,1060-h+1,12):
            box=(x,y,x+w,y+h)
            clash=sum(weight*intersects(box,region)/(w*h) for weight,region in protected)
            cost=clash*180+abs(y-preferred)*.05+(47-size)*.85
            if best is None or cost<best[0]:
                best=(cost,tile,x,y)
    _,tile,x,y=best
    alpha=tile[:,:,3:4].astype(np.float32)/255
    return tile[:,:,:3][:,:,::-1]*alpha,1-alpha,x,y


def burn_hook(frame,card,opacity=1):
    color,base,x,y=card
    h,w=color.shape[:2]
    region=frame[y:y+h,x:x+w]
    region[:]=(region*(1-(1-base)*opacity)+color*opacity).astype(np.uint8)
