"""Render content-aware portrait clips, retaining the original audio."""
from collections import Counter
import hashlib
import json
import re
import subprocess
import wave

import numpy as np

import clip_composition as composition
import clip_overlay as overlay
import explain_overlay as explaining
from clip_review import seams
from clip_selection import phrases
from field_cut import split_captions
import media
from portrait import FPS, encoder
from caption_alignment import caption_slices
from reframe import SubjectTracker, decoder, embedded_caption_top, layout_wh

RATE = 48000
PROPERTY_MEASURE = re.compile(
    r"(?:[¥$￥]\s*)?\d+(?:[,，]\d{3})*(?:\.\d+)?\s*(?:平方(?:米|英尺)|平米|万(?:元)?|元(?:/月)?|"
    r"室\s*\d*厅?|公里|分钟|%|square (?:feet|met(?:er|re)s)|sq\.?\s*ft\.?|bedrooms?|bathrooms?|rooms?)", re.I
)


def field_caption_spans(text):
    protected = tuple(match.span() for match in PROPERTY_MEASURE.finditer(text))
    begin = 0
    for _, stop in caption_slices(text, 25):
        if stop <= begin:
            continue
        for a, b in protected:
            if a < stop < b:
                stop = a if a - begin >= 10 else b
                break
        if stop > begin:
            yield begin, stop
            begin = stop
    if begin < len(text):
        yield begin, len(text)


def aligned_cues(rows,segments,edits,*,field=False,whole=False):
    offset=0
    for index,(begin,end) in enumerate(segments):
        for row in rows:
            if row["start"]>=end or row["end"]<=begin:
                continue
            key=f"{row['start']:.3f}"
            label=edits.get(key,row["text"])
            words=[] if key in edits else [dict(w,start=w["start"]-begin+offset)
                                            for w in row.get("words",[]) if begin<=w["start"]<end]
            if row.get("words") and key not in edits:
                label="".join(w["text"] for w in words).strip()
            a,b=max(begin,row["start"]),min(end,row["end"])
            if field and b-a < .13 and not words:
                continue
            if label.strip():
                if whole:
                    complete = (not row.get("words") and a <= row["start"]+.06 and b >= row["end"]-.06
                                or bool(row.get("words")) and len(words)==len(row["words"]))
                    token = hashlib.sha256(f"{key}|{a:.3f}|{b:.3f}|{label.strip()}".encode("utf-8")).hexdigest()
                    cue = dict(start=a-begin+offset,end=b-begin+offset,text=label.strip(),segment=index,key=token,
                               source_start=a,source_end=b)
                    if complete and key not in edits and row.get("translation"):
                        cue["translation"] = row["translation"]
                    yield cue
                elif row.get("translation"):
                    yield dict(start=a-begin+offset,end=b-begin+offset,text=label,
                               translation=row["translation"],segment=index)
                elif words:
                    yield dict(start=a-begin+offset,end=b-begin+offset,text=label,words=words,segment=index)
                else:
                    spans = field_caption_spans(label) if field else caption_slices(label,25)
                    for x,y in spans:
                        yield dict(start=a-begin+offset+(b-a)*x/len(label),
                                   end=a-begin+offset+(b-a)*y/len(label),text=label[x:y].strip(),segment=index)
        offset+=round((end-begin)*FPS)/FPS


def clip_cues(rows, clip, *, for_translation=False):
    production = clip.get("production") or {}
    edits = clip.get("edits", {})
    source_cues = list(phrases(rows))
    if production.get("caption_boundaries"):
        display_splits = [split for split in production["caption_boundaries"] if f"{split['cue']:.3f}" not in edits]
        source_cues = list(split_captions(source_cues, display_splits))
    mode = clip.get("subtitle_mode", "auto")
    scoped = clip.get("subtitle_translations", {})
    if mode == "source" and not for_translation:
        source_cues = [{k: v for k, v in cue.items() if k != "translation"} for cue in source_cues]
    segments = [(s["start"], s["end"]) for s in clip["segments"]]
    whole = for_translation or mode == "bilingual" or (mode == "auto" and bool(scoped))
    cues = list(aligned_cues(source_cues, segments, edits, field=bool(production), whole=whole))
    if whole:
        for cue in cues:
            if value := scoped.get(cue["key"]):
                cue["translation"] = value
    return cues


def build_hook(path,shape,segments,clip,net,bilingual=False):
    if not clip["hook"]:
        return None
    protected=[]
    n=0
    elapsed=0
    sample_rate=composition.SAMPLES_PER_SECOND
    for (begin,end),(w,h,trace,top) in zip(segments,shape):
        length=min(end-begin,overlay.HOOK_SECONDS-elapsed)
        if length<=0:
            break
        sw=max(2,round(w*320/max(w,h)/2)*2)
        sh=max(2,round(h*320/max(w,h)/2)*2)
        with decoder(path,begin,length,sw,sh,fps=sample_rate) as stream:
            i=0
            while raw:=stream.read(sw*sh*3):
                if len(raw)!=sw*sh*3:
                    break
                frame=np.frombuffer(raw,"uint8").reshape(sh,sw,3)
                view=trace[min(i,len(trace)-1)]
                composed=composition.compose(frame,view.mode,composition.targets(view,None),top,view.focus,view.content)
                faces=composition.detect(net,composed)
                protected.extend(overlay.protected_boxes(view.mode,faces,clip["caption"]!="off",bilingual=bilingual))
                i+=1
                n+=1
        elapsed+=end-begin
    return overlay.place_hook(clip["hook"],clip.get("placement","auto"),
                              [(weight/max(1,n),box) for weight,box in protected])


def aligned_facts(segments,facts,ranges,title):
    mapped=[];offset=0
    for begin,end in segments:
        for fact in facts:
            left=max(begin,fact["start"])
            right=min(end,fact["end"])
            if right-left>=.25:
                for a,b,mode in ranges:
                    if mode not in overlay.FACT_LAYOUTS:
                        continue
                    start=max(a,offset+left-begin,overlay.HOOK_SECONDS if title else 0)
                    stop=min(b,offset+right-begin)
                    if stop-start>=.04:
                        value=dict(fact,start=start,end=stop,source_start=left)
                        if mapped and abs(mapped[-1]["end"]-start)<.045 and all(
                            mapped[-1][k]==value[k] for k in ("label","value","source_start")):
                            mapped[-1]["end"]=stop
                        else:
                            mapped.append(value)
        offset+=round((end-begin)*FPS)/FPS
    last=0
    for fact in sorted(mapped,key=lambda f:f["start"]):
        fact["start"]=max(last,fact["start"])
        if fact["end"]-fact["start"]>=.25:
            last=fact["end"]
            yield fact


def aligned_chapters(segments, chapters, ranges, hook):
    offset = 0
    next_label = overlay.HOOK_SECONDS if hook else 0
    last_label = ""
    for begin, end in segments:
        for chapter in chapters:
            if chapter["label"] == last_label:
                continue
            left = max(begin, chapter["start"])
            right = min(end, chapter["end"])
            if right - left < 1.5:
                continue
            position = offset + left - begin
            start = max(position, next_label)
            for a, b, mode in ranges:
                if a <= start < b and mode == "property":
                    stop = min(b, offset + right - begin, start + 2.5)
                    if stop - start >= 1.35:
                        yield {**chapter, "start": start, "end": stop}
                        next_label = stop + .4
                        last_label = chapter["label"]
                    break
        offset += round((end - begin) * FPS) / FPS


def frame_count(segments):
    return sum(round((s["end"] - s["start"]) * FPS) for s in segments)


def render(path,source,rows,clip,folder,report,*,progress=None,explainer=None):
    cues = clip_cues(rows, clip)
    if clip.get("subtitle_mode") == "bilingual" and clip["caption"] != "off":
        from subtitle_translation import missing_clip_cues
        total, missing = missing_clip_cues(cues)
        if not total:
            raise ValueError("所选片段没有可配对的中英字幕。请导入字幕，或切换为原文字幕。")
        if missing:
            raise ValueError(f"这条短片还有 {len(missing)} 句缺译，请先为这条短片补齐译文。")
    net=SubjectTracker().net
    segments=[(s["start"],s["end"]) for s in clip["segments"]]
    shape=[];counts=Counter();ranges=[];offset=0;review=[]
    report("检查剪切接缝")
    for seam in seams(path,source,rows,clip["segments"],FPS):
        review.append(dict(start=seam["time"],kind="seam",risk=seam["risk"],
                           text="接缝靠近发声，请回听" if seam["risk"] else "试听剪辑接缝"))
    sample_rate=composition.SAMPLES_PER_SECOND
    for i,(begin,end) in enumerate(segments,1):
        report(f"识别镜头主体 · {i}/{len(segments)} 段")
        w,h=layout_wh(path,begin)
        trace=composition.analyze(path,begin,end-begin,w,h,net,clip["layout"],report) if w/h>.57 else [
            composition.View(True,"vertical",[])]
        points=clip.get("facts",[])
        if clip["layout"]=="auto" and points:
            trace=[view._replace(mode="fact") if view.mode=="track" and any(
                f["start"]-.10<=begin+j/sample_rate<f["end"]+.10 for f in points) else view
                for j,view in enumerate(trace)]
        duration=round((end-begin)*FPS)/FPS
        for j,view in enumerate(trace):
            a=offset+j/sample_rate
            b=offset+min(duration,(j+1)/sample_rate) if j+1<len(trace) else offset+duration
            if b<=a:
                break
            if ranges and ranges[-1][2]==view.mode:
                ranges[-1]=(ranges[-1][0],b,view.mode)
            else:
                ranges.append((a,b,view.mode))
        top=embedded_caption_top(path,begin,end-begin) if clip["caption"]!="off" and w/h>.57 else 1
        if top<1 and any(v.mode in ("chart","general") for v in trace):
            review.append(dict(start=round(offset,2),kind="captions",risk=True,text="疑似含原片内嵌字幕，请检查双字幕"))
        shape.append((w,h,trace,top))
        offset+=duration
    production=clip.get("production") or {}
    facts=list(aligned_facts(segments,clip.get("facts",[]),ranges,clip["hook"]))
    chapters=list(aligned_chapters(segments,production.get("chapters",[]),ranges,clip["hook"]))
    plan=explainer or {}
    cards=[card for card in plan.get("cards", []) if card.get("enabled", True)]
    intervals=explaining.schedule(cards,segments,FPS)
    subtitle_count, subtitle_files = overlay.write(folder,cues,clip["caption"],ranges,facts,chapters)
    hook=build_hook(path,shape,segments,clip,net,bilingual=any(cue.get("translation") for cue in cues))
    inserts=None
    if intervals:
        # ASS is burned after frame composition, so reserve its rows before drawing cards.
        graphics=[(event["start"],event["end"],rows) for events,rows in
                  ((facts,overlay.FACT_ROWS),(chapters,overlay.CHAPTER_ROWS)) for event in events]
        if hook is not None:
            y=hook[3]
            graphics.append((0,overlay.HOOK_SECONDS,(y,y+len(hook[0]))))
        captions={mode: ((y-overlay.SPEECH_CLEARANCE,y+overlay.SPEECH_CLEARANCE),)
                  for mode,y in overlay.CAPTION_Y.items()} if subtitle_count else {}
        inserts=explaining.Inserts(intervals,graphics,captions,FPS)
    for a,b,mode in ranges:
        if mode=="chart" and b-a>=2.5:
            review.append(dict(start=round(a,2),kind="chart",risk=False,text="检查手机上能否读清图表"))
    for fact in facts:
        review.append(dict(start=round(fact["start"],2),kind="fact",risk=False,text=fact["value"]))
    preset=plan.get("music", "none")
    music=explaining.Music(preset,RATE,frame_count(clip["segments"])*RATE//FPS) if preset!="none" else None
    with wave.open(str(folder/"audio.wav"),"wb") as wav:
        wav.setparams((2,2,RATE,0,"NONE","not compressed"))
        for begin,end in segments:
            frames=round((end-begin)*FPS)
            n=frames*RATE//FPS
            data=subprocess.check_output([media.FF,"-v","error","-ss",str(begin),"-i",str(path),"-t",str(end-begin),
                "-vn","-ac","2","-ar",str(RATE),"-f","s16le","-"],timeout=90,
                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) if source["audio"] else b""
            pcm=np.frombuffer(data,"<i2").reshape(-1,2)[:n].copy()
            if len(pcm)!=n:pcm=np.pad(pcm,((0,n-len(pcm)),(0,0)))
            fade=min(384,len(pcm)//3)
            pcm[:fade]=(pcm[:fade]*np.linspace(0,1,fade)[:,None]).astype("<i2")
            if fade:
                pcm[-fade:]=(pcm[-fade:]*np.linspace(1,0,fade)[:,None]).astype("<i2")
            if music:
                music.mix(pcm)
            wav.writeframes(pcm.tobytes())
    total=0
    normalize_dialogue = bool(production and production.get("normalize_dialogue", clip.get("evidence")))
    audio_filter = "loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000" if normalize_dialogue and source["audio"] else None
    with encoder(folder,["-i",folder/"audio.wav"],audio_filter=audio_filter) as output:
        if progress:
            progress(0)
        for (begin,end),(w,h,trace,top) in zip(segments,shape):
            centers=None;previous=None;frames=round((end-begin)*FPS)
            last_frame=None
            with decoder(path,begin,end-begin,w,h) as stream:
                i=0
                while raw:=stream.read(w*h*3):
                    if len(raw)!=w*h*3:raise ValueError("视频解码未完成。")
                    if i>=frames:continue
                    frame=np.frombuffer(raw,"uint8").reshape(h,w,3)
                    shot=trace[min(i*sample_rate//FPS,len(trace)-1)]
                    if shot.mode!=previous or (shot.cut and i*sample_rate%FPS==0):
                        centers=composition.targets(shot,None).copy()
                    else:
                        target=composition.targets(shot,centers)
                        delta=target-centers
                        centers+=np.clip(np.where(abs(delta)<.011,0,delta)*.16,-.012,.012)
                    occupied=[] if inserts else None
                    last_frame=composition.compose(frame,shot.mode,centers,top,shot.focus,shot.content,
                                                   occupied_rows=occupied)
                    encoded=last_frame
                    if inserts:
                        encoded=inserts.draw(encoded,total,shot.mode,occupied)
                    if hook is not None and total/FPS<overlay.HOOK_SECONDS:
                        if encoded is last_frame:
                            encoded=last_frame.copy()
                        overlay.burn_hook(encoded,hook)
                    output.write(encoded.tobytes());counts[shot.mode]+=1
                    previous=shot.mode;i+=1;total+=1
                    if total % 25 == 0 and progress:
                        progress(total)
                    elif total % 75 == 0:
                        report(f"正在生成竖屏 · {round(total/FPS)} / {round(offset)} 秒")
            if last_frame is None:raise ValueError("选取的时间范围没有画面。")
            for _ in range(frames-i):
                encoded=last_frame
                if inserts:
                    encoded=inserts.draw(encoded,total,previous,occupied)
                if hook is not None and total/FPS<overlay.HOOK_SECONDS:
                    if encoded is last_frame:
                        encoded=last_frame.copy()
                    overlay.burn_hook(encoded,hook)
                output.write(encoded.tobytes());counts[previous]+=1;total+=1
                if total % 25 == 0 and progress:
                    progress(total)
        report("正在完成 MP4 文件")
    for name in ("audio.wav","caption.ass"):(folder/name).unlink()
    stats = dict(duration=round(total/FPS,2),cues=subtitle_count,layouts=dict(counts),facts=facts,
                 review=sorted(review,key=lambda r:r["start"]),
                 composition=[dict(start=round(a,2),end=round(b,2),mode=mode) for a,b,mode in ranges])
    if subtitle_files:
        stats["subtitle_files"] = subtitle_files
    if plan:
        stats["explainer"]={"music": preset, **(inserts.report() if inserts else
                             {"inserted": [], "skipped_no_space": []})}
    if production:
        frame = 0
        timeline = []
        for segment in clip["segments"]:
            length = round((segment["end"] - segment["start"]) * FPS)
            timeline.append(dict(source_in=segment["start"], source_out=segment["end"],
                                 timeline_in_frame=frame, timeline_out_frame=frame + length,
                                 role=segment["role"], label=segment["note"]))
            frame += length
        descriptor = dict(version=1, title=clip["title"], preset=production["preset"],
                          source=dict(name=source.get("name", path.name), duration=source["duration"]),
                          picture=dict(width=720, height=1280, fps=FPS), segments=timeline,
                          chapters=production.get("chapters",[]), source_quotes=clip.get("evidence",[]),
                          video="short.mp4", subtitles="captions.srt")
        (folder/"timeline.json").write_text(json.dumps(descriptor, ensure_ascii=False, indent=2), encoding="utf-8")
        stats["timeline_filename"] = "timeline.json"
    return stats
