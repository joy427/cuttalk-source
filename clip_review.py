"""Assess cut points using source words and short PCM samples."""
import bisect
import math
import subprocess

import numpy as np

from clip_selection import phrases
import media

RATE = 8000
FPS = 25
WINDOW = .42


def edge(path, duration, at, words, starts, audio):
    if not .04<at<duration-.04 or not audio:
        return {"time":at,"risk":False,"text":"源文件边界" if audio else "无音轨"}
    begin=max(0,at-WINDOW)
    end=min(duration,at+WINDOW)
    pcm=subprocess.check_output([media.FF,"-v","error","-ss",str(begin),"-i",str(path),
        "-t",str(end-begin),"-map","0:a:0","-ar",str(RATE),"-ac","1","-f","s16le","-"],
        timeout=12,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    samples=np.frombuffer(pcm,"<i2").astype(np.float32)/32768
    width=160
    if len(samples)<width*3:
        return {"time":at,"risk":True,"text":"切点音频过短，请试听"}
    # Measure 20 ms on each side of the exact cut. Quiet search uses a window of the same size.
    power=np.convolve(samples*samples,np.full(width*2,1/(width*2),np.float32),mode="valid")
    times=begin+(np.arange(len(power))+width)/RATE
    here=int(np.argmin(abs(times-at)))
    db=10*np.log10(np.maximum(power,1e-10))
    lo=bisect.bisect_left(starts,at-.55)
    hi=bisect.bisect_right(starts,at+.22)
    nearby=words[lo:hi]
    interior=next((w for w in nearby if w["start"]+.045<at<w["end"]-.065),None)
    near=np.where(abs(times-at)<=.16)[0]
    floor=float(np.percentile(db[near],15))
    sharp=bool(db[here]>-32 and db[here]-floor>=6)
    risky=bool((interior is not None and db[here]>-43) or sharp)
    result=dict(time=at,risk=risky,db=round(float(db[here]),1),
                text="切点靠近发声，请试听" if risky else "波形抽查与词时间未见明显断字")
    if not risky:
        return result
    allowed=np.ones(len(near),dtype=bool)
    for word in nearby:
        # ASR commonly extends a word into the adjacent pause. Permit the quiet
        # tail of that word only when its reported end coincides with this cut.
        tail=.10 if abs(word["end"]-at)<.035 else .025
        allowed&=(times[near]<=word["start"]+.016)|(times[near]>=word["end"]-tail)
    slots=near[allowed & (db[near]<min(-34,db[here]-6))]
    if len(slots):
        best=slots[np.argmin(db[slots]+20*abs(times[slots]-at))]
        suggested=round(float(times[best]),3)
        if abs(suggested-at)>=.02:
            result["suggested"]=suggested
    if interior:
        result["word"]=interior["text"]
    return result


def word_index(rows):
    words=sorted((w for row in phrases(rows) for w in row.get("words",[])),key=lambda w:w["start"])
    return words,[w["start"] for w in words]


def refine(path,source,rows,segments,maximum, *, allow_unlabelled=False, waveform_only=False):
    if not source["audio"] or (not allow_unlabelled and not any(s.get("role") for s in segments)):
        return segments
    words,starts=word_index(rows)
    if not words and not waveform_only:
        return segments
    points={}
    changed=[]
    for s in segments:
        values={}
        for k in ("start","end"):
            at=s[k]
            if at not in points:
                points[at]=edge(path,source["duration"],at,words,starts,True).get("suggested",at)
            values[k]=points[at]
        changed.append(dict(s,**values) if values["end"]-values["start"]>=.2 else s)
    if sum(s["end"]-s["start"] for s in changed)>maximum+.001:
        return segments
    return changed


def seams(path,source,rows,segments,fps=FPS):
    words,starts=word_index(rows)
    report=[]
    offset=0
    for i,(left,right) in enumerate(zip(segments,segments[1:])):
        offset+=round((left["end"]-left["start"])*fps)/fps
        a,b=left["end"],right["start"]
        if math.isclose(a,b,abs_tol=.025):
            continue
        edges=[edge(path,source["duration"],at,words,starts,source["audio"]) for at in (a,b)]
        report.append(dict(index=i,time=round(offset,3),out=edges[0],entry=edges[1],
                           risk=any(x["risk"] for x in edges)))
    return report
