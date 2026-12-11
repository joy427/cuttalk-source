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
CONTIGUOUS = .001
SEARCH = .16
MICRO_FADE_MS = 3
ROOM_TONE_FADE_MS = 36


def is_contiguous(end, start):
    return math.isclose(end, start, abs_tol=CONTIGUOUS)


def edge(path, duration, at, words, starts, audio, *, side="start"):
    if not audio:
        return dict(time=at, risk=False, text="无音轨", quiet_ms=0, fade_ms=0)
    if not .02 < at < duration - .02:
        return dict(time=at, risk=False, text="源文件边界", quiet_ms=0, fade_ms=MICRO_FADE_MS)
    begin=max(0,at-WINDOW)
    end=min(duration,at+WINDOW)
    try:
        pcm=subprocess.check_output([media.FF,"-v","error","-ss",str(begin),"-i",str(path),
            "-t",str(end-begin),"-map","0:a:0","-ar",str(RATE),"-ac","2","-f","s16le","-"],
            stderr=subprocess.DEVNULL, timeout=12,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    except (OSError, subprocess.SubprocessError):
        return dict(time=at, risk=True, text="未能检测这处波形，请试听", quiet_ms=0, fade_ms=MICRO_FADE_MS)
    samples=np.frombuffer(pcm,"<i2").reshape(-1,2).astype(np.float32)/32768
    width=80
    if len(samples)<width*3:
        return dict(time=at, risk=True, text="切点音频过短，请试听", quiet_ms=0, fade_ms=MICRO_FADE_MS)
    # Measure each stereo channel independently. A mono downmix can cancel audible material.
    window = np.full(width*2, 1/(width*2), np.float32)
    power = np.maximum(*(np.convolve(channel*channel, window, mode="valid") for channel in samples.T))
    times=begin+(np.arange(len(power))+width)/RATE
    here=int(np.argmin(abs(times-at)))
    if abs(times[here]-at) > .025:
        return dict(time=at, risk=True, text="切点附近音频不足，请试听", quiet_ms=0, fade_ms=MICRO_FADE_MS)
    db=10*np.log10(np.maximum(power,1e-10))
    lo=bisect.bisect_left(starts,at-.8)
    hi=bisect.bisect_right(starts,at+.22)
    nearby=words[lo:hi]
    interior=next((w for w in nearby if w["start"]+.045<at<w["end"]-.065),None)
    near=np.where(abs(times-at)<=SEARCH)[0]
    floor=float(np.percentile(db[near],15))
    threshold = min(-37., max(-48., floor + 5.))
    retained = db[here:here+RATE//20] if side=="start" else db[max(0,here-RATE//20+1):here+1][::-1]
    active = np.flatnonzero(retained > threshold)
    quiet_ms = math.floor((int(active[0]) if len(active) else len(retained)) * 1000 / RATE)
    # A loud window can be speech, music or background noise. Only reliable quiet gets a longer taper.
    risky = bool(db[here] > threshold or (interior is not None and db[here] > -48))
    result=dict(time=at,risk=risky,db=round(float(db[here]),1),quiet_ms=quiet_ms,
                fade_ms=MICRO_FADE_MS if risky else max(MICRO_FADE_MS, min(ROOM_TONE_FADE_MS, quiet_ms)),
                text=("切点靠近词内发声，请试听" if interior else "切点附近仍有明显声音，请试听")
                if risky else "波形与词时码未见明显断字")
    if not risky:
        return result
    allowed=np.ones(len(near),dtype=bool)
    for word in nearby:
        # ASR commonly extends a word into the adjacent pause. Permit the quiet
        # tail of that word only when its reported end coincides with this cut.
        tail=.10 if abs(word["end"]-at)<.035 else .025
        allowed&=(times[near]<=word["start"]+.016)|(times[near]>=word["end"]-tail)
    # Suggest an outward adjustment only, so a reviewed edit never removes previously selected speech.
    outward=times[near] < at-.018 if side=="start" else times[near] > at+.018
    slots=near[allowed & outward & (db[near]<min(threshold,db[here]-6))]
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
    for i, s in enumerate(segments):
        values={}
        joined={"start":i > 0 and is_contiguous(segments[i-1]["end"],s["start"]),
                "end":i+1 < len(segments) and is_contiguous(s["end"],segments[i+1]["start"])}
        for k in ("start","end"):
            at=s[k]
            identity=(at,k)
            if s.get("locked") or joined[k]:
                values[k]=at
            else:
                if identity not in points:
                    points[identity]=edge(path,source["duration"],at,words,starts,True,side=k).get("suggested",at)
                values[k]=points[identity]
        changed.append(dict(s,**values) if values["end"]-values["start"]>=.2 else s)
    if sum(s["end"]-s["start"] for s in changed)>maximum+.001:
        return segments
    if any(left["end"] <= right["start"] and adjusted_left["end"] > adjusted_right["start"]
           for left,right,adjusted_left,adjusted_right in zip(segments,segments[1:],changed,changed[1:])):
        return segments
    return changed


def seams(path,source,rows,segments,fps=FPS):
    words,starts=word_index(rows)
    report=[]
    offset=0
    for i,(left,right) in enumerate(zip(segments,segments[1:])):
        offset+=round((left["end"]-left["start"])*fps)/fps
        a,b=left["end"],right["start"]
        if is_contiguous(a,b):
            continue
        out=edge(path,source["duration"],a,words,starts,source["audio"],side="end")
        entry=edge(path,source["duration"],b,words,starts,source["audio"],side="start")
        report.append(dict(index=i,time=round(offset,3),source_gap=round(b-a,3),out=out,entry=entry,
                           risk=out["risk"] or entry["risk"]))
    return report
