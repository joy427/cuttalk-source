"""Freeze source-to-export review points alongside the delivered video."""

import math


def spans(segments, fps):
    clock = 0
    for segment in segments:
        a, b = segment["start"], segment["end"]
        frames = round((b-a)*fps)
        yield a, b, clock/fps, (clock+frames)/fps
        clock += frames


def evidence_points(clip, fps):
    locations = tuple(spans(clip["segments"], fps))
    beat_labels = {(beat["start"], beat["end"]): beat.get("label", "")
                   for beat in (clip.get("complete") or {}).get("beats", ())}
    titles = {"hook":"开场", "context":"前提", "explain":"论据", "end":"结果"}
    items = []
    for entry in clip.get("evidence", ()):
        start, end = entry.get("start"), entry.get("end")
        if not all(type(value) in (float, int) and math.isfinite(value) for value in (start,end)) or end <= start:
            continue
        for a, b, output, output_stop in locations:
            if not (a-.001 <= start < end <= b+.001):
                continue
            role = entry.get("role", "")
            quote = entry.get("quote", "")
            mark = entry.get("kind") == "visual_mark"
            if not mark and not quote:
                continue
            label = entry.get("label") or beat_labels.get((start,end)) or titles.get(role,"原片依据")
            point = dict(role=role,label=label,kind="visual_mark" if mark else "quote",
                         source_start=round(start,3),source_end=round(end,3),
                         output_start=round(output+max(0,start-a),3),
                         output_end=round(min(output_stop,output+end-a),3))
            if quote:
                point["quote"] = quote
            items.append(point)
    return sorted(items,key=lambda entry:entry["output_start"])


def build(clip, source, stats, fps):
    duration = stats.get("duration")
    if type(duration) not in (int,float) or not math.isfinite(duration) or duration <= 0:
        duration = sum(round((segment["end"]-segment["start"])*fps) for segment in clip["segments"])/fps
    opening = dict(start=0, end=min(5,duration))
    ending = dict(start=max(0,round(duration-5,3)),end=duration)
    points = evidence_points(clip,fps)
    details = clip.get("complete") or {}
    flags = []
    for message in details.get("warnings", [])[:8]:
        flags.append(dict(code="context",severity="review",message=message))
    if details and not points:
        flags.append(dict(code="evidence_missing",severity="review",message="这版没有可定位的叙事依据，请对照原片核对。"))
    if details and not (stats.get("motion", {}).get("opening") or any(
            item["role"] in ("hook","context") and item["output_start"] < opening["end"] for item in points)):
        flags.append(dict(code="opening",severity="review",at=0,message="前 5 秒缺少明确的主题标记，请预览开场。"))
    for index, issue in enumerate(stats.get("review", [])):
        if issue.get("risk") and issue.get("text"):
            flags.append(dict(code=f"{issue.get('kind','technical')}-{index}", severity="review",
                              at=issue["start"], message=issue["text"]))
    return dict(version=1,source=source["file"],duration=duration,windows=dict(opening=opening,ending=ending),
                evidence=points,flags=flags[:24])
